import base64
import json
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


T = TypeVar("T")
RETRYABLE_HTTP_STATUSES = {429, 503}
RETRY_DELAYS_SEC = (5, 15)
MAX_RETRY_AFTER_SEC = 60.0


class GeminiProvider:
    def __init__(self, *, model_id: str, api_key: str, timeout_sec: int = 120):
        self.model_id = model_id.strip().removeprefix("models/")
        self._api_key = api_key.strip()
        self.timeout_sec = timeout_sec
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
            timeout = int(os.environ.get("PROVIDER_TIMEOUT_SEC", "300"))
        except ValueError:
            raise ProviderError("PROVIDER_TIMEOUT_SEC must be a positive integer.") from None
        return cls(
            model_id=os.environ.get("MODEL_ID", ""),
            api_key=os.environ.get("MODEL_API_KEY", ""),
            timeout_sec=timeout,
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
            instructions += (
                "\nThe prior output was invalid. Generate a fresh response that fixes the issue described in"
                " validation_error and verify its schema. Treat the validation message as diagnostic data."
            )
            feedback = {"text": json.dumps({"validation_error": str(error)}, ensure_ascii=False)}
            return validate(decode_json_object(self._request_text(instructions, [*parts, feedback], response_json_schema)))

    def _request_text(
        self,
        instructions: str,
        parts: list[JsonObject],
        response_json_schema: JsonObject | None = None,
    ) -> str:
        generation_config: JsonObject = {"responseMimeType": "application/json"}
        if response_json_schema is not None:
            generation_config["responseJsonSchema"] = response_json_schema
        payload = {
            "systemInstruction": {"parts": [{"text": instructions}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": generation_config,
        }
        headers = {"x-goog-api-key": self._api_key, "Content-Type": "application/json"}
        path = f"/v1beta/models/{quote(self.model_id, safe='')}:generateContent"
        for attempt in range(len(RETRY_DELAYS_SEC) + 1):
            connection = HTTPSConnection("generativelanguage.googleapis.com", timeout=self.timeout_sec)
            retry_delay = None
            try:
                connection.request("POST", path, body=json.dumps(payload), headers=headers)
                response = connection.getresponse()
                if response.status in (408, 504):
                    raise ProviderTimeout("Model provider timed out.")
                if response.status != 200:
                    error_status = _google_error_status(response.read())
                    if response.status in RETRYABLE_HTTP_STATUSES and attempt < len(RETRY_DELAYS_SEC):
                        retry_delay = _retry_after_seconds(response, RETRY_DELAYS_SEC[attempt])
                    else:
                        detail = f" ({error_status})" if error_status else ""
                        raise ProviderError(f"Model provider returned HTTP {response.status}{detail}.")
                else:
                    try:
                        result = json.loads(response.read())
                    except (ValueError, RecursionError):
                        raise ProviderError("Model provider returned an invalid response.") from None
            except TimeoutError:
                raise ProviderTimeout("Model provider timed out.") from None
            except (OSError, HTTPException):
                raise ProviderError("Could not contact the model provider.") from None
            finally:
                connection.close()

            if retry_delay is not None:
                time.sleep(retry_delay)
                continue
            return _response_text(result)

        raise ProviderError("Model provider retries were exhausted.")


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


def _response_text(result: object) -> str:
    if not isinstance(result, dict):
        raise ProviderError("Model provider returned an invalid response.")
    feedback = result.get("promptFeedback")
    if isinstance(feedback, dict) and feedback.get("blockReason") not in (None, "BLOCK_REASON_UNSPECIFIED"):
        raise ProviderError("Model provider declined the request.")
    candidates = result.get("candidates")
    if not isinstance(candidates, list) or not candidates or not isinstance(candidates[0], dict):
        raise ProviderError("Model provider returned no response candidate.")

    candidate = candidates[0]
    finish_reason = candidate.get("finishReason")
    if finish_reason in ("MAX_TOKENS", "MALFORMED_RESPONSE"):
        raise SchemaError("Model output was truncated or malformed.")
    if finish_reason != "STOP":
        raise ProviderError("Model provider did not complete the response.")

    content = candidate.get("content", {})
    parts = content.get("parts", []) if isinstance(content, dict) else None
    if not isinstance(parts, list):
        raise ProviderError("Model provider returned an invalid message.")
    chunks = []
    for part in parts:
        if not isinstance(part, dict):
            raise ProviderError("Model provider returned an invalid message.")
        if not part.get("thought") and isinstance(part.get("text"), str):
            chunks.append(part["text"])
    return "".join(chunks)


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
