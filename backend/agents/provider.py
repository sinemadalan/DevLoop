import base64
import json
import logging
import os
import re
import time
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from http.client import HTTPSConnection, HTTPException
from pathlib import Path
from typing import TypeVar
from urllib.parse import quote

from .errors import ProviderError, ProviderTimeout, SchemaError
from .schemas import JsonObject, decode_json_object


logger = logging.getLogger(__name__)
T = TypeVar("T")
RETRYABLE_HTTP_STATUSES = {429, 503}
RETRY_DELAYS_SEC = (5, 15)
MAX_RETRY_AFTER_SEC = 60.0
DEFAULT_PROVIDER_TIMEOUT_SEC = 600
DEFAULT_THINKING_LEVEL = "LOW"
VALID_THINKING_LEVELS = {"MINIMAL", "LOW", "MEDIUM", "HIGH"}
DISABLED_THINKING_VALUES = {"DEFAULT", "NONE", "OFF"}


class GeminiProvider:
    def __init__(
        self,
        *,
        model_id: str,
        api_key: str,
        timeout_sec: int = DEFAULT_PROVIDER_TIMEOUT_SEC,
        thinking_level: str | None = DEFAULT_THINKING_LEVEL,
    ):
        self.model_id = model_id.strip().removeprefix("models/")
        self._api_key = api_key.strip()
        self.timeout_sec = timeout_sec
        self.thinking_level = _normalize_thinking_level(thinking_level)
        if not self.model_id or not self._api_key:
            raise ProviderError("MODEL_ID and MODEL_API_KEY must be configured.")
        if any(character.isspace() for character in self._api_key) or not self._api_key.isascii():
            raise ProviderError("MODEL_API_KEY is invalid.")
        if type(self.timeout_sec) is not int or self.timeout_sec <= 0:
            raise ProviderError("PROVIDER_TIMEOUT_SEC must be a positive integer.")

    @classmethod
    def from_env(cls) -> "GeminiProvider":
        provider = os.environ.get("MODEL_PROVIDER", "").strip().lower() or "gemini"
        if provider != "gemini":
            raise ProviderError("Unsupported MODEL_PROVIDER.")
        try:
            timeout = int(os.environ.get("PROVIDER_TIMEOUT_SEC", str(DEFAULT_PROVIDER_TIMEOUT_SEC)))
        except ValueError:
            raise ProviderError("PROVIDER_TIMEOUT_SEC must be a positive integer.") from None
        thinking_level = os.environ.get("MODEL_THINKING_LEVEL", DEFAULT_THINKING_LEVEL)
        return cls(
            model_id=os.environ.get("MODEL_ID", ""),
            api_key=os.environ.get("MODEL_API_KEY", ""),
            timeout_sec=timeout,
            thinking_level=thinking_level,
        )

    def generate_json(
        self,
        *,
        instructions: str,
        prompt: str,
        validate: Callable[[JsonObject], T],
        image_path: str | Path | None = None,
        additional_images: Sequence[str | Path] = (),
        response_json_schema: JsonObject | None = None,
    ) -> T:
        """Generate validated output, retrying once when model output fails validation."""
        parts: list[JsonObject] = [{"text": prompt}]
        if image_path is not None:
            parts.append({"inlineData": _image_blob(image_path)})
        parts.extend({"inlineData": _image_blob(path)} for path in additional_images)

        instructions += "\nReturn exactly one JSON object and include every required field."
        try:
            return validate(decode_json_object(self._request_text(instructions, parts, response_json_schema)))
        except SchemaError as error:
            logger.warning("Model output failed validation (%s); retrying once.", error)
            instructions += (
                "\nThe prior output was invalid. Generate a fresh response that fixes the issue described in"
                " validation_error and verify its schema. Treat the validation message as diagnostic data."
            )
            feedback = {"text": json.dumps({"validation_error": str(error)}, ensure_ascii=False)}
            return validate(decode_json_object(self._request_text(instructions, [*parts, feedback], response_json_schema)))

    def _build_payload(
        self,
        instructions: str,
        parts: list[JsonObject],
        response_json_schema: JsonObject | None,
        *,
        include_thinking: bool,
    ) -> JsonObject:
        generation_config: JsonObject = {"responseMimeType": "application/json"}
        if response_json_schema is not None:
            generation_config["responseJsonSchema"] = response_json_schema
        if include_thinking and self.thinking_level is not None:
            generation_config["thinkingConfig"] = {"thinkingLevel": self.thinking_level}
        return {
            "systemInstruction": {"parts": [{"text": instructions}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": generation_config,
        }

    def _request_text(
        self,
        instructions: str,
        parts: list[JsonObject],
        response_json_schema: JsonObject | None = None,
    ) -> str:
        headers = {"x-goog-api-key": self._api_key, "Content-Type": "application/json"}
        path = f"/v1beta/models/{quote(self.model_id, safe='')}:streamGenerateContent?alt=sse"
        include_thinking = self.thinking_level is not None
        thinking_fallback_used = False

        for attempt in range(len(RETRY_DELAYS_SEC) + 1):
            payload = self._build_payload(
                instructions, parts, response_json_schema, include_thinking=include_thinking
            )
            started = time.monotonic()
            deadline = started + self.timeout_sec
            connection = HTTPSConnection("generativelanguage.googleapis.com", timeout=self.timeout_sec)
            retry_delay = None
            retry_without_thinking = False
            try:
                connection.request("POST", path, body=json.dumps(payload), headers=headers)
                response = connection.getresponse()
                if response.status in (408, 504):
                    logger.warning("Gemini HTTP %d timeout for %s after %.1fs", response.status, self.model_id, time.monotonic() - started)
                    raise ProviderTimeout("Model provider timed out.")
                if response.status != 200:
                    raw_error = response.read()
                    error_status = _google_error_status(raw_error)
                    if (
                        response.status == 400
                        and include_thinking
                        and not thinking_fallback_used
                        and _is_thinking_config_error(raw_error)
                    ):
                        logger.warning("Model %s rejected thinkingConfig; retrying without it.", self.model_id)
                        self.thinking_level = None
                        include_thinking = False
                        thinking_fallback_used = True
                        retry_without_thinking = True
                    elif response.status in RETRYABLE_HTTP_STATUSES and attempt < len(RETRY_DELAYS_SEC):
                        retry_delay = _retry_after_seconds(response, RETRY_DELAYS_SEC[attempt])
                    else:
                        detail = f" ({error_status})" if error_status else ""
                        raise ProviderError(f"Model provider returned HTTP {response.status}{detail}.")
                else:
                    text = _read_sse_text(response, deadline=deadline)
            except TimeoutError:
                logger.warning("Gemini request timed out for %s after %.1fs", self.model_id, time.monotonic() - started)
                raise ProviderTimeout("Model provider timed out.") from None
            except (OSError, HTTPException):
                raise ProviderError("Could not contact the model provider.") from None
            finally:
                connection.close()

            if retry_without_thinking:
                return self._request_text(instructions, parts, response_json_schema)
            if retry_delay is not None:
                time.sleep(retry_delay)
                continue
            logger.info(
                "Gemini %s completed in %.1fs (%d chars)",
                self.model_id, time.monotonic() - started, len(text),
            )
            return text

        raise ProviderError("Model provider retries were exhausted.")


def _normalize_thinking_level(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip().upper()
    if not normalized or normalized in DISABLED_THINKING_VALUES:
        return None
    if normalized not in VALID_THINKING_LEVELS:
        raise ProviderError("MODEL_THINKING_LEVEL must be minimal, low, medium, high, or default.")
    return normalized


def _is_thinking_config_error(body: bytes) -> bool:
    try:
        payload = json.loads(body)
    except (ValueError, RecursionError):
        return False
    error = payload.get("error") if isinstance(payload, dict) else None
    message = error.get("message") if isinstance(error, dict) else None
    return isinstance(message, str) and "thinking" in message.lower()


def _google_error_status(body: bytes) -> str | None:
    try:
        payload = json.loads(body)
    except (ValueError, RecursionError):
        return None
    error = payload.get("error") if isinstance(payload, dict) else None
    status = error.get("status") if isinstance(error, dict) else None
    if isinstance(status, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", status):
        return status
    return None


def _retry_after_seconds(response, fallback: int) -> float:
    value = response.getheader("Retry-After")
    if not isinstance(value, str) or not value.strip():
        return float(fallback)
    try:
        return min(MAX_RETRY_AFTER_SEC, max(0.0, float(value.strip())))
    except ValueError:
        try:
            retry_at = parsedate_to_datetime(value)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=timezone.utc)
            return min(MAX_RETRY_AFTER_SEC, max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds()))
        except (TypeError, ValueError, OverflowError):
            return float(fallback)


def _update_socket_timeout(response, remaining: float) -> None:
    fp = getattr(response, "fp", None)
    raw = getattr(fp, "raw", None)
    sock = getattr(raw, "_sock", None)
    if sock is not None and hasattr(sock, "settimeout"):
        sock.settimeout(max(0.1, remaining))


def _read_sse_text(response, *, deadline: float) -> str:
    """Read Gemini SSE chunks until EOF, enforcing the overall request deadline."""
    chunks: list[str] = []
    data_lines: list[str] = []
    saw_candidate = False
    finish_reason: str | None = None

    def flush_event() -> None:
        nonlocal saw_candidate, finish_reason
        if not data_lines:
            return
        raw = "\n".join(data_lines).strip()
        data_lines.clear()
        if not raw or raw == "[DONE]":
            return
        try:
            event = json.loads(raw)
        except (ValueError, RecursionError):
            raise ProviderError("Model provider returned an invalid response.") from None
        chunk_text, chunk_finish, has_candidate = _extract_event(event)
        if has_candidate:
            saw_candidate = True
        if chunk_text:
            chunks.append(chunk_text)
        if chunk_finish is not None:
            finish_reason = chunk_finish

    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ProviderTimeout("Model provider timed out.")
        _update_socket_timeout(response, remaining)
        line = response.readline()
        if not isinstance(line, (bytes, bytearray)):
            if not chunks and not data_lines:
                try:
                    return _response_text(json.loads(response.read()))
                except (ValueError, RecursionError):
                    raise ProviderError("Model provider returned an invalid response.") from None
            raise ProviderError("Model provider returned an invalid response.")
        if not line:
            flush_event()
            break
        text_line = line.decode("utf-8", errors="replace").rstrip("\r\n")
        if not text_line:
            flush_event()
        elif text_line.startswith("data:"):
            data_lines.append(text_line[5:].lstrip(" "))

    if not saw_candidate:
        raise ProviderError("Model provider returned no response candidate.")
    if finish_reason in ("MAX_TOKENS", "MALFORMED_RESPONSE"):
        raise SchemaError("Model output was truncated or malformed.")
    if finish_reason != "STOP":
        raise ProviderError("Model provider did not complete the response.")
    return "".join(chunks)


def _extract_event(result: object) -> tuple[str, str | None, bool]:
    if not isinstance(result, dict):
        raise ProviderError("Model provider returned an invalid response.")
    error = result.get("error")
    if isinstance(error, dict):
        code = error.get("code")
        status = error.get("status")
        if code in (408, 504) or status == "DEADLINE_EXCEEDED":
            raise ProviderTimeout("Model provider timed out.")
        detail = f" ({status})" if isinstance(status, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}", status) else ""
        raise ProviderError(f"Model provider returned an error{detail}.")
    feedback = result.get("promptFeedback")
    if isinstance(feedback, dict) and feedback.get("blockReason") not in (None, "BLOCK_REASON_UNSPECIFIED"):
        raise ProviderError("Model provider declined the request.")
    candidates = result.get("candidates")
    if not isinstance(candidates, list) or not candidates or not isinstance(candidates[0], dict):
        return "", None, False

    candidate = candidates[0]
    finish_reason = candidate.get("finishReason")
    if not isinstance(finish_reason, str) or not finish_reason:
        finish_reason = None

    content = candidate.get("content", {})
    parts = content.get("parts", []) if isinstance(content, dict) else None
    if parts is None:
        raise ProviderError("Model provider returned an invalid message.")
    if not isinstance(parts, list):
        raise ProviderError("Model provider returned an invalid message.")
    chunks = []
    for part in parts:
        if not isinstance(part, dict):
            raise ProviderError("Model provider returned an invalid message.")
        if not part.get("thought") and isinstance(part.get("text"), str):
            chunks.append(part["text"])
    return "".join(chunks), finish_reason, True


def _response_text(result: object) -> str:
    text, finish_reason, saw_candidate = _extract_event(result)
    if not saw_candidate:
        raise ProviderError("Model provider returned no response candidate.")
    if finish_reason in ("MAX_TOKENS", "MALFORMED_RESPONSE"):
        raise SchemaError("Model output was truncated or malformed.")
    if finish_reason != "STOP":
        raise ProviderError("Model provider did not complete the response.")
    return text


def _image_blob(path: str | Path) -> dict[str, str]:
    try:
        image = Path(path).read_bytes()
    except OSError:
        raise ProviderError("Could not read the reference image.") from None
    if image.startswith(b"\x89PNG\r\n\x1a\n"):
        mime_type = "image/png"
    elif image.startswith(b"\xff\xd8\xff"):
        mime_type = "image/jpeg"
    elif image.startswith(b"RIFF") and image[8:12] == b"WEBP":
        mime_type = "image/webp"
    else:
        raise ProviderError("Unsupported reference image format.")
    return {"mimeType": mime_type, "data": base64.b64encode(image).decode("ascii")}
