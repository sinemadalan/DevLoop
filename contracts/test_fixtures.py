import json
import re
import unittest
from pathlib import Path


CONTRACTS = Path(__file__).resolve().parent


class FixtureConsistency(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixtures = {
            path.stem: json.loads(path.read_text(encoding="utf-8"))
            for path in (CONTRACTS / "fixtures").glob("*.json")
        }

    def test_api_examples_match_fixtures(self):
        doc = (CONTRACTS / "api.md").read_text(encoding="utf-8")
        samples = [json.loads(text) for text in re.findall(r"""```json\n(.*?)\n```""", doc, re.DOTALL)]
        for name in ("health", "run_running", "run_completed", "versions_list",
                     "version_files", "version_file_binary"):
            self.assertIn(self.fixtures[name], samples, name)
        events = [json.loads(text) for text in re.findall(r"^data: (.+)$", doc, re.MULTILINE)]
        self.assertEqual(events[-1], self.fixtures["events"][-1])

    def test_run_versions_and_events_match(self):
        completed = self.fixtures["run_completed"]
        running = self.fixtures["run_running"]
        versions = self.fixtures["versions_list"]["items"]
        passed, failed = versions
        events = self.fixtures["events"]
        project = self.fixtures["projects_list"]["items"][0]
        self.assertEqual(completed["id"], running["id"])
        self.assertEqual(completed["id"], self.fixtures["run_create_202"]["run_id"])
        self.assertEqual(completed["reference_url"], f"/runs/{completed['id']}/reference")
        self.assertEqual(completed["reference_url"], running["reference_url"])
        self.assertEqual(completed["latest_version_id"], passed["id"])
        self.assertEqual(completed["last_successful_version_id"], passed["id"])
        self.assertEqual(running["latest_version_id"], failed["id"])
        self.assertEqual(project["latest_viewable_version_id"], passed["id"])
        self.assertEqual(passed["base_version_id"], failed["id"])
        self.assertEqual(self.fixtures["diff"]["base_version_id"], failed["id"])
        self.assertEqual([event["seq"] for event in events], list(range(1, len(events) + 1)))
        self.assertEqual([event["round"] for event in events], [0] * 6 + [1] * 4)
        self.assertEqual(events[-1]["status"], completed["status"])
        self.assertEqual(events[-1]["round"], completed["round"])
        self.assertTrue(all(event["run_id"] == completed["id"] for event in events))
        self.assertTrue(all(event["level"] in ("info", "warn", "error") for event in events))
        for version in versions:
            self.assertIsInstance(version["preview_available"], bool)
            self.assertEqual(version["round"], next(
                event["round"] for event in events if event["version_id"] == version["id"]
            ))

    def test_report_plan_and_evidence_reference_same_checks(self):
        completed = self.fixtures["run_completed"]
        versions = {v["id"]: v for v in self.fixtures["versions_list"]["items"]}
        for name in ("report_failed", "report_passed"):
            with self.subTest(name=name):
                report = self.fixtures[name]
                version = versions[report["version_id"]]
                self.assertEqual(report["round"], version["round"])
                self.assertEqual(report["fix_rounds"], version["round"])
                self.assertEqual(report["mode"], completed["mode"])
                self.assertEqual(report["model_id"], completed["model_id"])
                checks = {check["id"]: check for check in report["checks"]}
                plan = {check["id"]: check for check in report["test_plan"]["checks"]}
                self.assertEqual(plan.keys(), checks.keys())
                requirements = {item["id"] for item in report["design_spec"]["requirements"]}
                artifacts = {item["id"] for item in report["artifacts"]}
                for check in checks.values():
                    self.assertIn(check["requirement_id"], requirements)
                    self.assertEqual(check["requirement_id"], plan[check["id"]]["requirement_id"])
                    self.assertLessEqual(set(check["evidence_ids"]), artifacts)
                for change in report["expectation_changes"]:
                    check = checks[change["check_id"]]
                    self.assertEqual(change["requirement_id"], check["requirement_id"])
                    self.assertEqual(change["new_expected"], check["expected"])

    def test_file_fixtures_agree_with_file_list(self):
        sizes = {file["path"]: file["size"] for file in self.fixtures["version_files"]["files"]}
        text = self.fixtures["version_file_content"]
        binary = self.fixtures["version_file_binary"]
        self.assertEqual(len(text["content"].encode("utf-8")), sizes[text["path"]])
        self.assertGreater(sizes[binary["path"]], 0)
        self.assertIsNone(binary["content"])
        self.assertIs(binary["binary"], True)
