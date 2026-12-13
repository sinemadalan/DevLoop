import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import create_autospec

from backend.agents.errors import SchemaError
from backend.agents.runner import DRIVER, run_checks
from backend.agents.source import template_files
from backend.app.engine.contract import Sandbox, SandboxResult


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.workdir = Path(self.enterContext(TemporaryDirectory()))
        self.sandbox = create_autospec(Sandbox, instance=True)
        self.sandbox.available.return_value = True
        self.files = template_files() | {"src/main.tsx": "export {}"}
        self.plan = json.loads((DRIVER / "fixtures/event-discovery.json").read_text(encoding="utf-8"))

    def test_unavailable_sandbox_leaves_all_checks_not_run(self):
        self.sandbox.available.return_value = False
        result = run_checks(self.files, self.plan, self.sandbox, self.workdir, timeout_sec=45)
        self.assertFalse(result.isolation_available)
        self.assertEqual(result.build["status"], "not_run")
        self.assertTrue(all(check["status"] == "not_run" for check in result.checks))
        self.assertEqual(list(self.workdir.iterdir()), [])
        self.sandbox.run.assert_not_called()

    def test_rejects_a_modified_manifest_before_running_a_command(self):
        self.files["package.json"] = '{"scripts": {"build": "custom script"}}'
        with self.assertRaisesRegex(SchemaError, "fixed React template"):
            run_checks(self.files, self.plan, self.sandbox, self.workdir, timeout_sec=45)
        self.sandbox.run.assert_not_called()

    def test_invokes_one_sandbox_and_returns_build_results_and_evidence(self):
        self.sandbox.run.side_effect = self._reply
        result = run_checks(self.files, self.plan, self.sandbox, self.workdir, timeout_sec=45)
        self.sandbox.run.assert_called_once()
        self.assertEqual(result.build["status"], "passed")
        self.assertTrue((Path(result.dist_dir) / "index.html").is_file())
        self.assertEqual(result.artifact_files, [("check-1.txt", b"visible", "log")])
        self.assertEqual(result.checks[0]["evidence_ids"], [result.artifacts[0]["id"]])
        self.assertEqual(result.checks[0]["expected"], self.plan["checks"][0]["expected"])

    def test_reports_a_sandbox_timeout(self):
        self.sandbox.run.return_value = SandboxResult(-1, "", "", True)
        result = run_checks(self.files, self.plan, self.sandbox, self.workdir, timeout_sec=45)
        self.assertTrue(result.timed_out)
        self.assertIsNone(result.dist_dir)
        self.assertTrue(all(check["status"] == "not_run" for check in result.checks))

    def test_rejects_artifact_paths_outside_the_output_tree(self):
        def reply(workdir, command, timeout, *, env):
            outcome = self._reply(workdir, command, timeout, env=env)
            result_path = Path(workdir) / "output" / "result.json"
            body = json.loads(result_path.read_text(encoding="utf-8"))
            body["artifacts"] = ["../test-plan.json"]
            result_path.write_text(json.dumps(body), encoding="utf-8")
            return outcome

        self.sandbox.run.side_effect = reply
        result = run_checks(self.files, self.plan, self.sandbox, self.workdir, timeout_sec=45)
        self.assertEqual(result.build["status"], "not_run")
        self.assertEqual(result.artifact_files, [])

    def test_stages_world_accessible_workspace_for_unprivileged_container(self):
        seen_modes = {}

        def reply(workdir, command, timeout, *, env):
            path = Path(workdir)
            seen_modes["workdir"] = path.stat().st_mode & 0o777
            seen_modes["driver_dir"] = (path / "driver").stat().st_mode & 0o777
            seen_modes["driver_file"] = (path / "driver/run.mjs").stat().st_mode & 0o777
            seen_modes["source_file"] = (path / "project/src/main.tsx").stat().st_mode & 0o777
            return self._reply(workdir, command, timeout, env=env)

        self.sandbox.run.side_effect = reply
        result = run_checks(self.files, self.plan, self.sandbox, self.workdir, timeout_sec=45)
        self.assertEqual(result.build["status"], "passed")
        self.assertEqual(seen_modes["workdir"], 0o777)
        self.assertEqual(seen_modes["driver_dir"] & 0o555, 0o555)
        self.assertEqual(seen_modes["driver_file"] & 0o444, 0o444)
        self.assertEqual(seen_modes["source_file"] & 0o444, 0o444)

    def _reply(self, workdir, command, timeout, *, env):
        self.assertEqual((command, timeout), (["node", "driver/run.mjs"], 45))
        self.assertEqual(env, {})
        path = Path(workdir)
        self.assertEqual((path / "project/package.json").read_bytes(), self.files["package.json"].encode("utf-8"))
        self.assertEqual(json.loads((path / "driver/test-plan.json").read_text(encoding="utf-8")), self.plan)
        output = path / "output"
        (output / "dist").mkdir(parents=True)
        (output / "dist/index.html").write_text("<!doctype html>")
        (output / "artifacts").mkdir()
        (output / "artifacts/check-1.txt").write_bytes(b"visible")
        (output / "result.json").write_text(json.dumps({
            "build": {"status": "passed", "logs": "vite build succeeded"},
            "findings": [],
            "artifacts": ["check-1.txt"],
            "checks": [
                {"id": check["id"], "status": "passed", "observed": "visible", "files": ["check-1.txt"]}
                for check in self.plan["checks"]
            ],
        }), encoding="utf-8")
        return SandboxResult(0, "", "", False)
