import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import create_autospec
from uuid import UUID, uuid4

from backend.agents.errors import ProviderError, SchemaError
from backend.agents.provider import GeminiProvider
from backend.agents.runner import DRIVER, RunnerResult
from backend.agents.tester import PNG_SIGNATURE, TEST_PLAN_RESPONSE_SCHEMA, FrozenTestPlan, build_report, plan_tests
from backend.app.engine.contract import RunContext, VersionSnapshot


CONTRACT_FIXTURES = Path(__file__).resolve().parents[3] / "contracts" / "fixtures"


class TesterTests(unittest.TestCase):
    def setUp(self):
        self.report_fixture = json.loads((CONTRACT_FIXTURES / "report_passed.json").read_text(encoding="utf-8"))
        self.spec = self.report_fixture["design_spec"]
        self.plan = json.loads((DRIVER / "fixtures/event-discovery.json").read_text(encoding="utf-8"))
        self.plan["checks"] = self.plan["checks"][:5]
        self.plan["checks"][3]["mandatory"] = True
        self.ctx = RunContext("run-id", "project-id", "Koyu temalı etkinlikler yap.", None, None, "test-model")
        self.provider = create_autospec(GeminiProvider, instance=True)
        self.provider.generate_json.side_effect = lambda **kwargs: kwargs["validate"](self.plan)

    def test_tester_only_sees_requirements_and_reference_before_the_code(self):
        self.ctx.base_version = VersionSnapshot("base-id", 1, {"src/main.tsx": "previous source"}, None)
        self.ctx.image_path = "reference.png"
        frozen = plan_tests(self.ctx, self.spec, self.provider)

        request = self.provider.generate_json.call_args.kwargs
        self.assertEqual(request["image_path"], "reference.png")
        self.assertEqual(request["response_json_schema"], TEST_PLAN_RESPONSE_SCHEMA)
        self.assertEqual(json.loads(request["prompt"]), {
            "request": self.ctx.prompt, "pages": self.spec["pages"],
            "requirements": self.spec["requirements"], "behavior": self.spec["behavior"],
        })
        expected = frozen.snapshot()["checks"][0]["expected"]
        self.plan["checks"][0]["expected"] = "Changed source plan"
        frozen.snapshot()["checks"][0]["expected"] = "Changed runner copy"
        self.assertEqual(frozen.snapshot()["checks"][0]["expected"], expected)

    def test_text_only_plan_restricts_schema_method_to_browser(self):
        self.ctx.image_path = None
        plan_tests(self.ctx, self.spec, self.provider)
        schema = self.provider.generate_json.call_args.kwargs["response_json_schema"]
        methods = schema["properties"]["checks"]["items"]["properties"]["method"]["enum"]
        self.assertEqual(methods, ["browser"])

    def test_missing_mandatory_checks_and_unknown_requirements_are_schema_errors(self):
        removed = self.plan["checks"].pop()
        with self.assertRaisesRegex(SchemaError, "missing a mandatory check"):
            plan_tests(self.ctx, self.spec, self.provider)
        self.plan["checks"].append(dict(removed, requirement_id="R99"))
        with self.assertRaisesRegex(SchemaError, "unknown requirement"):
            plan_tests(self.ctx, self.spec, self.provider)

    def test_require_executable_assertions_and_reject_external_navigation(self):
        for actions, message in (
            ([{"type": "open", "route": "#/discover"}], "must contain an assertion"),
            ([{"type": "open", "route": "https://example.com/"}], "relative to the preview"),
        ):
            with self.subTest(actions=actions):
                self.plan["checks"][0]["actions"] = actions
                with self.assertRaisesRegex(SchemaError, message):
                    plan_tests(self.ctx, self.spec, self.provider)

    def test_count_and_columns_require_integer_values_in_schema_and_validation(self):
        actions = [
            {"type": "count", "selector": "article", "value": 0},
            {"type": "columns", "selector": ".event-grid", "value": 1},
        ]
        check = self.plan["checks"][0]
        check["actions"] = actions
        frozen = plan_tests(self.ctx, self.spec, self.provider)
        self.assertEqual(frozen.snapshot()["checks"][0]["actions"], actions)

        schema = self.provider.generate_json.call_args.kwargs["response_json_schema"]
        check_fields = schema["properties"]["checks"]["items"]["properties"]
        variants = check_fields["actions"]["items"]["oneOf"]
        for action in actions:
            kind = action["type"]
            with self.subTest(kind=kind):
                variant = next(item for item in variants if item["properties"]["type"]["enum"] == [kind])
                self.assertEqual(set(variant["required"]), {"type", "selector", "value"})
                self.assertEqual(variant["properties"]["selector"], {"type": "string"})
                self.assertEqual(variant["properties"]["value"], {"type": "integer", "minimum": action["value"]})

            for invalid in ({}, {"value": "1"}, {"value": True}, {"value": 1.5}, {"value": action["value"] - 1}):
                with self.subTest(kind=kind, invalid=invalid):
                    check["actions"] = [{"type": kind, "selector": action["selector"], **invalid}]
                    with self.assertRaisesRegex(SchemaError, f"{kind} requires a valid integer value"):
                        plan_tests(self.ctx, self.spec, self.provider)

    def test_normalizes_compact_tester_actions_to_runner_contract(self):
        actions = [
            {"open": "#/discover"},
            {"click": "nav a[href='#/discover']"},
            {"fill": "input[aria-label='Search']", "value": "Music"},
            {"select": "select[name='category']", "value": "Music"},
            {"text": "main h1", "value": "Discover"},
            {"press": "Tab"},
            {"role": "button", "name": "Save"},
            {"count": "article", "value": 2},
            {"columns": ".event-grid", "value": 1},
            {"reload": True},
            {"no_overflow": True},
        ]
        self.plan["checks"][0]["actions"] = actions

        normalized = plan_tests(self.ctx, self.spec, self.provider).snapshot()["checks"][0]["actions"]

        self.assertEqual(normalized, [
            {"type": "open", "route": "#/discover"},
            {"type": "click", "selector": "nav a[href='#/discover']"},
            {"type": "fill", "selector": "input[aria-label='Search']", "value": "Music"},
            {"type": "select", "selector": "select[name='category']", "value": "Music"},
            {"type": "text", "selector": "main h1", "value": "Discover"},
            {"type": "press", "key": "Tab"},
            {"type": "role", "role": "button", "name": "Save"},
            {"type": "count", "selector": "article", "value": 2},
            {"type": "columns", "selector": ".event-grid", "value": 1},
            {"type": "reload"},
            {"type": "no_overflow"},
        ])

    def test_explicit_expectation_correction_is_recorded_in_the_report(self):
        original = FrozenTestPlan.from_plan(self.plan)
        first = self.plan["checks"][0]
        actions = [{"type": "count", "selector": "article", "value": 3}]
        with self.assertRaises(SchemaError):
            original.correct_expectation(first["id"], "Three cards", "", actions=actions)
        updated = original.correct_expectation(first["id"], "Three cards", "Original request requires three cards.", actions=actions)
        report, _ = self._report(updated, RunnerResult({"status": "not_run", "logs": ""}, [], [], 100))

        self.assertEqual(original.snapshot()["checks"][0]["expected"], first["expected"])
        self.assertEqual(report["checks"][0]["expected"], "Three cards")
        self.assertEqual(report["checks"][0]["status"], "not_run")
        self.assertEqual(report["test_plan"]["checks"][0]["actions"], actions)
        self.assertEqual(report["expectation_changes"], [{
            "check_id": first["id"], "requirement_id": first["requirement_id"], "original_expected": first["expected"],
            "new_expected": "Three cards", "reason": "Original request requires three cards.",
        }])

    def test_report_uses_runner_observations_and_keeps_frozen_expectations(self):
        frozen = FrozenTestPlan.from_plan(self.plan)
        first = self.plan["checks"][0]
        run_result = RunnerResult(
            {"status": "passed", "logs": "build log"},
            [{"id": first["id"], "status": "failed", "expected": "different", "observed": "One card", "evidence_ids": []}],
            ["Expected two cards"], 120,
        )
        report, files = self._report(frozen, run_result, round_number=1)
        self.assertEqual(report.keys(), self.report_fixture.keys())
        self.assertEqual((report["round"], report["fix_rounds"], report["duration_ms"], report["model_id"]), (1, 1, 120, "test-model"))
        self.assertEqual(report["checks"][0]["expected"], first["expected"])
        self.assertEqual(report["checks"][0]["observed"], "One card")
        self.assertEqual(report["checks"][0]["status"], "failed")
        self.assertEqual(report["checks"][1]["status"], "not_run")
        self.assertEqual(files, [])
        self.provider.generate_json.assert_not_called()

    def test_visual_review_attaches_both_images_and_retains_human_review(self):
        reference = PNG_SIGNATURE + b"fixture reference"
        screenshot = PNG_SIGNATURE + b"fixture screenshot"
        self.ctx.image_path = str(Path(self.enterContext(TemporaryDirectory())) / "analysis.png")
        Path(self.ctx.image_path).write_bytes(reference)
        artifact_id = str(uuid4())
        review = self.plan["checks"][3]
        result = RunnerResult(
            {"status": "passed", "logs": ""},
            [{"id": review["id"], "status": "review_required", "observed": "Captured preview", "evidence_ids": [artifact_id]}],
            [], 125, [{"id": artifact_id, "kind": "screenshot", "path": "artifacts/desktop.png"}],
            [("desktop.png", screenshot, "screenshot")],
        )

        def compare(**kwargs):
            self.assertEqual(kwargs["image_path"].read_bytes(), reference)
            self.assertEqual(kwargs["additional_images"][0].read_bytes(), screenshot)
            return kwargs["validate"]({"findings": ["Both images show a dark main region."]})

        self.provider.generate_json.side_effect = compare
        frozen = FrozenTestPlan.from_plan(self.plan)
        report, files = self._report(frozen, result)
        check = report["checks"][3]
        self.assertEqual(check["status"], "review_required")
        self.assertEqual(report["findings"], ["R4: Both images show a dark main region."])
        self.assertEqual(files, [("desktop.png", screenshot, "screenshot"), ("reference.png", reference, "screenshot")])
        self.assertEqual(check["evidence_ids"], [item["id"] for item in report["artifacts"]])
        self.assertEqual(UUID(check["evidence_ids"][1]).version, 4)

        self.provider.generate_json.side_effect = ProviderError("provider unavailable")
        fallback, fallback_files = self._report(frozen, result)
        self.assertEqual(fallback["checks"][3]["status"], "review_required")
        self.assertEqual(fallback_files, files)
        self.assertIn("comparison was unavailable", fallback["findings"][0])

    def _report(self, frozen, result, **kwargs):
        return build_report(self.ctx, self.report_fixture["version_id"], self.spec, frozen, result, self.provider, **kwargs)
