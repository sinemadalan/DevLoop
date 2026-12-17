import base64
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

from backend.agents.errors import ProviderError, ProviderTimeout, SchemaError
from backend.agents.prompts import DEVELOPER_INSTRUCTIONS, TESTER_INSTRUCTIONS
from backend.agents.provider import GeminiProvider
from backend.agents.schemas import validate_design_spec, validate_test_plan


FIXTURES = Path(__file__).resolve().parents[3] / "contracts" / "fixtures"


def _sse_response(events, *, status=200, retry_after=None):
    lines = []
    for event in events:
        lines.append(f"data: {json.dumps(event)}\r\n".encode("utf-8"))
        lines.append(b"\r\n")
    lines.append(b"")
    response = Mock(status=status)
    response.fp = None
    response.readline.side_effect = lines
    response.read.return_value = b"".join(lines)
    response.getheader.return_value = retry_after
    return response


def response_with(text, *, finish_reason="STOP", status=200, retry_after=None, error_status=None, error_message=None):
    if error_status or status != 200:
        response = Mock(status=status)
        error = {}
        if error_status:
            error["status"] = error_status
        if error_message:
            error["message"] = error_message
        body = {"error": error} if error else {}
        response.read.return_value = json.dumps(body).encode()
        response.getheader.return_value = retry_after
        return response
    mid = len(text) // 2
    events = [
        {"candidates": [{"content": {"parts": [{"text": "internal thinking", "thought": True}, {"text": text[:mid]}]}}]},
        {"candidates": [{"finishReason": finish_reason, "content": {"parts": [{"text": text[mid:]}]}}]},
    ]
    return _sse_response(events, status=status, retry_after=retry_after)


class GeminiProviderTests(unittest.TestCase):
    def setUp(self):
        self.spec = json.loads((FIXTURES / "report_passed.json").read_text(encoding="utf-8"))["design_spec"]
        self.provider = GeminiProvider(model_id="models/test-vision-model", api_key="test-key", timeout_sec=5)
        self.connection_factory = self.enterContext(patch("backend.agents.provider.HTTPSConnection"))
        self.connection = self.connection_factory.return_value

    def generate(self, image_path=None):
        return self.provider.generate_json(
            instructions=DEVELOPER_INSTRUCTIONS,
            prompt="Koyu temalı etkinlik keşfi oluştur.",
            image_path=image_path,
            validate=validate_design_spec,
        )

    def test_sends_text_and_reference_image_to_gemini(self):
        self.connection.getresponse.return_value = response_with(json.dumps(self.spec))
        image = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+aYKsAAAAASUVORK5CYII="
        )
        with TemporaryDirectory() as directory:
            path = Path(directory) / "reference.png"
            path.write_bytes(image)
            self.assertEqual(self.generate(path), self.spec)

        self.connection_factory.assert_called_once_with("generativelanguage.googleapis.com", timeout=5)
        args, kwargs = self.connection.request.call_args
        self.assertEqual(args, ("POST", "/v1beta/models/test-vision-model:streamGenerateContent?alt=sse"))
        self.assertEqual(kwargs["headers"]["x-goog-api-key"], "test-key")
        payload = json.loads(kwargs["body"])
        self.assertEqual(payload["generationConfig"]["responseMimeType"], "application/json")
        self.assertEqual(payload["generationConfig"]["thinkingConfig"], {"thinkingLevel": "LOW"})
        self.assertIn(DEVELOPER_INSTRUCTIONS, payload["systemInstruction"]["parts"][0]["text"])
        parts = payload["contents"][0]["parts"]
        self.assertEqual(parts[0]["text"], "Koyu temalı etkinlik keşfi oluştur.")
        self.assertEqual(parts[1]["inlineData"], {"mimeType": "image/png", "data": base64.b64encode(image).decode()})
        self.connection.close.assert_called_once()

    def test_retries_invalid_json_and_wrong_schema_once_each(self):
        for invalid, feedback in (
            ('{"pages":', "Model output is not valid JSON."),
            ('{"pages": 5}', "DesignSpec.pages is missing or has the wrong type."),
        ):
            with self.subTest(invalid=invalid):
                self.connection.request.reset_mock()
                self.connection.getresponse.side_effect = [
                    response_with(invalid),
                    response_with(json.dumps(self.spec)),
                ]
                self.assertEqual(self.generate(), self.spec)
                first, retry = [json.loads(call.kwargs["body"]) for call in self.connection.request.call_args_list]
                first_parts = first["contents"][0]["parts"]
                retry_parts = retry["contents"][0]["parts"]
                self.assertEqual(retry_parts[:-1], first_parts)
                self.assertEqual(json.loads(retry_parts[-1]["text"]), {"validation_error": feedback})
                self.assertIn("prior output was invalid", retry["systemInstruction"]["parts"][0]["text"])

    def test_two_invalid_outputs_raise_schema_error(self):
        self.connection.getresponse.side_effect = [response_with("{}"), response_with("{}")]
        with self.assertRaises(SchemaError):
            self.generate()
        self.assertEqual(self.connection.request.call_count, 2)

    def test_timeout_and_http_error_are_distinct_and_do_not_retry(self):
        unauthorized = Mock(status=401)
        unauthorized.read.return_value = b"{}"
        unauthorized.getheader.return_value = None
        for failure, error in ((TimeoutError(), ProviderTimeout), (unauthorized, ProviderError)):
            with self.subTest(error=error):
                self.connection.request.reset_mock()
                self.connection.getresponse.side_effect = [failure]
                with self.assertRaises(error) as raised:
                    self.generate()
                self.assertNotIn("test-key", str(raised.exception))
                self.assertEqual(self.connection.request.call_count, 1)

    def test_retries_429_and_503_and_honors_retry_after(self):
        self.connection.getresponse.side_effect = [
            response_with("", status=429, retry_after="7", error_status="RESOURCE_EXHAUSTED"),
            response_with("", status=503, error_status="UNAVAILABLE"),
            response_with(json.dumps(self.spec)),
        ]

        with patch("backend.agents.provider.time.sleep") as sleep:
            self.assertEqual(self.generate(), self.spec)

        self.assertEqual(self.connection.request.call_count, 3)
        self.assertEqual(sleep.call_args_list, [call(7.0), call(15.0)])

    def test_rate_limit_retries_at_most_twice_and_reports_google_status(self):
        self.connection.getresponse.side_effect = [
            response_with("", status=429, error_status="RESOURCE_EXHAUSTED")
            for _ in range(3)
        ]

        with patch("backend.agents.provider.time.sleep") as sleep:
            with self.assertRaisesRegex(ProviderError, r"HTTP 429 \(RESOURCE_EXHAUSTED\)") as raised:
                self.generate()

        self.assertEqual(self.connection.request.call_count, 3)
        self.assertEqual(sleep.call_args_list, [call(5.0), call(15.0)])
        self.assertNotIn("test-key", str(raised.exception))

    def test_blocked_requests_and_responses_are_provider_errors(self):
        blocked_prompt = _sse_response([{"promptFeedback": {"blockReason": "SAFETY", "blockReasonMessage": "details"}}])
        for response in (blocked_prompt, response_with("details", finish_reason="SAFETY")):
            with self.subTest(response=response):
                self.connection.request.reset_mock()
                self.connection.getresponse.side_effect = [response]
                with self.assertRaises(ProviderError) as raised:
                    self.generate()
                self.assertNotIn("details", str(raised.exception))
                self.assertEqual(self.connection.request.call_count, 1)

    def test_truncated_candidate_retries_even_when_its_json_is_valid(self):
        spec_json = json.dumps(self.spec)
        self.connection.getresponse.side_effect = [
            response_with(spec_json, finish_reason="MAX_TOKENS"),
            response_with(spec_json),
        ]
        self.assertEqual(self.generate(), self.spec)
        self.assertEqual(self.connection.request.call_count, 2)

    def test_reads_environment_configuration_and_validates_tester_output(self):
        check = {
            "id": "27136110-d55b-4728-a094-52b7b7270296",
            "requirement_id": "R5",
            "preconditions": ["Viewport is 390 px wide."],
            "steps": ["Open the discovery page.", "Measure the card positions."],
            "expected": "Cards are in a single column.",
            "method": "browser",
            "mandatory": True,
            "severity": "blocker",
        }
        invalid_plan = {"checks": [dict(check, steps="Open the discovery page.")]}
        valid_plan = {"checks": [check]}
        self.connection.getresponse.side_effect = [
            response_with(json.dumps(invalid_plan)),
            response_with(json.dumps(valid_plan)),
        ]
        with patch.dict("os.environ", {
            "MODEL_PROVIDER": "gemini", "MODEL_ID": "configured-model",
            "MODEL_API_KEY": "configured-key", "PROVIDER_TIMEOUT_SEC": "11",
        }, clear=True):
            provider = GeminiProvider.from_env()
        schema = {"type": "object", "properties": {"checks": {"type": "array"}}, "required": ["checks"]}
        plan = provider.generate_json(
            instructions=TESTER_INSTRUCTIONS, prompt="Etkinlikleri kontrol et.", validate=validate_test_plan,
            response_json_schema=schema,
        )
        self.assertEqual(plan, valid_plan)
        self.assertEqual(provider.model_id, "configured-model")
        self.assertEqual(self.connection_factory.call_count, 2)
        self.connection_factory.assert_called_with("generativelanguage.googleapis.com", timeout=11)
        payload = json.loads(self.connection.request.call_args.kwargs["body"])
        self.assertEqual(payload["generationConfig"]["responseJsonSchema"], schema)

    def test_defaults_provider_timeout_to_ten_minutes(self):
        with patch.dict("os.environ", {
            "MODEL_PROVIDER": "gemini", "MODEL_ID": "configured-model", "MODEL_API_KEY": "configured-key",
        }, clear=True):
            provider = GeminiProvider.from_env()

        self.assertEqual(provider.timeout_sec, 600)
        self.assertEqual(provider.thinking_level, "LOW")

    def test_falls_back_without_thinking_config_when_model_rejects_it(self):
        self.connection.getresponse.side_effect = [
            response_with(
                "", status=400, error_status="INVALID_ARGUMENT",
                error_message="Thinking level is not supported for this model.",
            ),
            response_with(json.dumps(self.spec)),
        ]
        self.assertEqual(self.generate(), self.spec)
        self.assertEqual(self.connection.request.call_count, 2)
        first, second = [json.loads(call.kwargs["body"]) for call in self.connection.request.call_args_list]
        self.assertIn("thinkingConfig", first["generationConfig"])
        self.assertNotIn("thinkingConfig", second["generationConfig"])
        self.assertIsNone(self.provider.thinking_level)

    def test_sse_midstream_deadline_exceeded_raises_provider_timeout(self):
        self.connection.getresponse.side_effect = [
            _sse_response([{"error": {"code": 504, "status": "DEADLINE_EXCEEDED", "message": "Deadline exceeded"}}])
        ]
        with self.assertRaises(ProviderTimeout):
            self.generate()
        self.assertEqual(self.connection.request.call_count, 1)

    def test_caps_oversized_retry_after_header(self):
        from backend.agents.provider import MAX_RETRY_AFTER_SEC, _retry_after_seconds

        class _Headers:
            def __init__(self, value):
                self._value = value
            def getheader(self, _name):
                return self._value

        self.assertEqual(_retry_after_seconds(_Headers("3600"), 5), MAX_RETRY_AFTER_SEC)
        self.assertEqual(_retry_after_seconds(_Headers("12"), 5), 12.0)
        self.assertEqual(_retry_after_seconds(_Headers("-3"), 5), 0.0)
