import base64
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from backend.agents.errors import ProviderError, ProviderTimeout, SchemaError
from backend.agents.prompts import DEVELOPER_INSTRUCTIONS, TESTER_INSTRUCTIONS
from backend.agents.provider import GeminiProvider
from backend.agents.schemas import validate_design_spec, validate_test_plan


FIXTURES = Path(__file__).resolve().parents[3] / "contracts" / "fixtures"


def response_with(text, *, finish_reason="STOP"):
    response = Mock(status=200)
    response.read.return_value = json.dumps({
        "candidates": [{
            "finishReason": finish_reason,
            "content": {"parts": [{"text": "internal thinking", "thought": True}, {"text": text}]},
        }],
    }).encode()
    return response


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
        self.assertEqual(args, ("POST", "/v1beta/models/test-vision-model:generateContent"))
        self.assertEqual(kwargs["headers"]["x-goog-api-key"], "test-key")
        payload = json.loads(kwargs["body"])
        self.assertEqual(payload["generationConfig"]["responseMimeType"], "application/json")
        self.assertIn(DEVELOPER_INSTRUCTIONS, payload["systemInstruction"]["parts"][0]["text"])
        parts = payload["contents"][0]["parts"]
        self.assertEqual(parts[0]["text"], "Koyu temalı etkinlik keşfi oluştur.")
        self.assertEqual(parts[1]["inlineData"], {"mimeType": "image/png", "data": base64.b64encode(image).decode()})
        self.connection.close.assert_called_once()

    def test_retries_invalid_json_and_wrong_schema_once_each(self):
        for invalid in ('{"pages":', '{"pages": 5}'):
            with self.subTest(invalid=invalid):
                self.connection.request.reset_mock()
                self.connection.getresponse.side_effect = [
                    response_with(invalid),
                    response_with(json.dumps(self.spec)),
                ]
                self.assertEqual(self.generate(), self.spec)
                first, retry = [json.loads(call.kwargs["body"]) for call in self.connection.request.call_args_list]
                self.assertEqual(first["contents"], retry["contents"])
                self.assertEqual(len(first["contents"][0]["parts"]), 1)
                self.assertIn("prior output was invalid", retry["systemInstruction"]["parts"][0]["text"])

    def test_two_invalid_outputs_raise_schema_error(self):
        self.connection.getresponse.return_value = response_with("{}")
        with self.assertRaises(SchemaError):
            self.generate()
        self.assertEqual(self.connection.request.call_count, 2)

    def test_timeout_and_http_error_are_distinct_and_do_not_retry(self):
        for failure, error in ((TimeoutError(), ProviderTimeout), (Mock(status=401), ProviderError)):
            with self.subTest(error=error):
                self.connection.request.reset_mock()
                self.connection.getresponse.side_effect = [failure]
                with self.assertRaises(error) as raised:
                    self.generate()
                self.assertNotIn("test-key", str(raised.exception))
                self.assertEqual(self.connection.request.call_count, 1)

    def test_blocked_requests_and_responses_are_provider_errors(self):
        blocked_prompt = Mock(status=200)
        blocked_prompt.read.return_value = b'{"promptFeedback":{"blockReason":"SAFETY","blockReasonMessage":"details"}}'
        for response in (blocked_prompt, response_with("details", finish_reason="SAFETY")):
            with self.subTest(response=response):
                self.connection.request.reset_mock()
                self.connection.getresponse.return_value = response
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

    def test_defaults_provider_timeout_to_five_minutes(self):
        with patch.dict("os.environ", {
            "MODEL_PROVIDER": "gemini", "MODEL_ID": "configured-model", "MODEL_API_KEY": "configured-key",
        }, clear=True):
            provider = GeminiProvider.from_env()

        self.assertEqual(provider.timeout_sec, 300)
