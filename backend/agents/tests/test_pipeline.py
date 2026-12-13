import json
import unittest
from pathlib import Path
from unittest.mock import DEFAULT, Mock, patch

from backend.agents.pipeline import _run
from backend.agents.runner import RunnerResult
from backend.agents.source import template_files
from backend.agents.tester import FrozenTestPlan
from backend.app.engine.contract import RunContext, VersionRef, VersionSnapshot


ROOT = Path(__file__).resolve().parents[3]


class FakePorts:
    """Small in-memory adapter implementing the engine ports used by C07."""

    def __init__(self):
        self.versions = {}
        self.statuses = {}
        self.reports = []
        self.builds = []
        self.events = []
        self.cancelled = False

    def emit(self, status, round, message, version_id=None, level="info"):
        self.events.append((status, round, version_id, level))

    def save_version(self, files, plan, summary, base_version_id, round, meta=None):
        version_id = f"v{len(self.versions) + 1}"
        self.versions[version_id] = VersionSnapshot(version_id, len(self.versions) + 1, files, plan)
        self.statuses[version_id] = "created"
        return VersionRef(version_id, len(self.versions))

    def save_build(self, version_id, dist_dir):
        self.builds.append((version_id, dist_dir))

    def save_report(self, version_id, report, artifacts):
        self.reports.append((version_id, report, artifacts))

    def set_version_status(self, version_id, status):
        self.statuses[version_id] = status

    def is_cancelled(self):
        return self.cancelled

    def get_version(self, version_id):
        return self.versions[version_id]


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.spec = json.loads((ROOT / "contracts/fixtures/report_passed.json").read_text(encoding="utf-8"))["design_spec"]
        self.test_plan = json.loads((ROOT / "runner/fixtures/event-discovery.json").read_text(encoding="utf-8"))
        self.frozen = FrozenTestPlan.from_plan(self.test_plan)
        self.ctx = RunContext("run-1", "project-1", "Etkinlik keşfi", None, None, "gemini-test")
        self.ports = FakePorts()
        self.runner = Mock()
        self.runner.available.return_value = True
        self.provider = Mock(model_id="gemini-test")

    def _setup_model(self, *, on_cancel=None):
        return patch.multiple(
            "backend.agents.pipeline",
            plan_design=DEFAULT,
            plan_tests=DEFAULT,
            generate_version=DEFAULT,
            run_checks=DEFAULT,
            build_report=DEFAULT,
        )

    def _configure_model_mocks(self, mocks):
        mocks["plan_design"].return_value = self.spec
        mocks["plan_tests"].return_value = self.frozen
        mocks["generate_version"].side_effect = self._save_generated_version
        mocks["run_checks"].side_effect = self._success_result
        mocks["build_report"].side_effect = self._build_report

    def _save_generated_version(self, ctx, spec, provider, ports, *, round_number, correction_version_id, findings):
        return ports.save_version(
            template_files() | {"src/main.tsx": "export {};"}, spec, f"round {round_number}",
            correction_version_id, round_number,
        )

    def _success_result(self, files, test_plan, runner, workdir, *, timeout_sec):
        checks = [
            {"id": check["id"], "requirement_id": check["requirement_id"], "expected": check["expected"],
             "severity": check["severity"], "status": "passed", "observed": check["expected"], "evidence_ids": []}
            for check in test_plan["checks"]
        ]
        return RunnerResult({"status": "passed", "logs": "ok"}, checks, [], 10, dist_dir="dist")

    def _build_report(self, ctx, version_id, spec, frozen, result, provider, *, round_number):
        return ({"checks": result.checks, "findings": result.findings, "round": round_number}, [])

    def test_fake_ports_complete_mobile_fixture_flow(self):
        with self._setup_model() as mocks:
            self._configure_model_mocks(mocks)
            outcome = _run(self.ctx, self.ports, self.runner, self.provider)

        self.assertEqual((outcome.status, outcome.latest_version_id, outcome.last_successful_version_id),
                         ("completed", "v1", "v1"))
        self.assertEqual(self.ports.statuses["v1"], "passed")
        self.assertEqual(len(self.ports.reports), 1)
        self.assertEqual(self.ports.builds[0][0], "v1")
        self.assertEqual(mocks["run_checks"].call_count, 1)
        sent_plan = mocks["run_checks"].call_args.args[1]
        mobile = next(check for check in sent_plan["checks"] if check["requirement_id"] == "R5")
        self.assertEqual(mobile["viewport"], "mobile")
        self.assertTrue(any(action["type"] == "columns" and action["value"] == 1 for action in mobile["actions"]))

    def test_failed_mobile_check_gets_one_fix_and_reuses_the_frozen_plan(self):
        first = self._success_result(None, self.test_plan, None, None, timeout_sec=300)
        mobile_id = next(check["id"] for check in self.test_plan["checks"] if check["requirement_id"] == "R5")
        first.checks = [dict(check, status="failed", observed="Two columns") if check["id"] == mobile_id else check
                        for check in first.checks]
        with self._setup_model() as mocks:
            self._configure_model_mocks(mocks)
            mocks["run_checks"].side_effect = [first, self._success_result(None, self.test_plan, None, None, timeout_sec=300)]
            outcome = _run(self.ctx, self.ports, self.runner, self.provider)

        self.assertEqual((outcome.status, outcome.latest_version_id, outcome.last_successful_version_id),
                         ("completed", "v2", "v2"))
        self.assertEqual([self.ports.statuses[key] for key in ("v1", "v2")], ["failed", "passed"])
        self.assertEqual([report[1]["round"] for report in self.ports.reports], [0, 1])
        self.assertEqual(mocks["plan_tests"].call_count, 1)
        self.assertEqual(mocks["run_checks"].call_args_list[0].args[1], mocks["run_checks"].call_args_list[1].args[1])
        self.assertEqual(mocks["generate_version"].call_args_list[1].kwargs["correction_version_id"], "v1")
        self.assertIn("Two columns", " ".join(mocks["generate_version"].call_args_list[1].kwargs["findings"]))

    def test_unavailable_sandbox_stops_before_any_model_work(self):
        self.runner.available.return_value = False
        with self._setup_model() as mocks:
            self._configure_model_mocks(mocks)
            outcome = _run(self.ctx, self.ports, self.runner, self.provider)

        self.assertEqual(outcome.status, "failed")
        self.assertEqual(outcome.error["code"], "ISOLATION_UNAVAILABLE")
        mocks["plan_design"].assert_not_called()
        mocks["generate_version"].assert_not_called()
        self.assertEqual(self.ports.versions, {})

    def test_stops_after_three_failed_fix_rounds(self):
        failed = self._success_result(None, self.test_plan, None, None, timeout_sec=300)
        failed.checks = [dict(check, status="failed", observed="Still two columns")
                         if check["requirement_id"] == "R5" else check for check in failed.checks]
        with self._setup_model() as mocks:
            self._configure_model_mocks(mocks)
            mocks["run_checks"].side_effect = [failed, failed, failed, failed]
            outcome = _run(self.ctx, self.ports, self.runner, self.provider)

        self.assertEqual((outcome.status, outcome.error["code"], outcome.latest_version_id),
                         ("failed", "TESTS_FAILED", "v4"))
        self.assertEqual(len(self.ports.versions), 4)
        self.assertEqual([self.ports.reports[i][1]["round"] for i in range(4)], [0, 1, 2, 3])
        self.assertEqual(mocks["generate_version"].call_count, 4)
        self.assertEqual(self.ports.statuses["v4"], "failed")


if __name__ == "__main__":
    unittest.main()
