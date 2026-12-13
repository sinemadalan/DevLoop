import json
import unittest
from pathlib import Path
from unittest.mock import Mock, create_autospec, patch

from backend.agents.developer import generate_version
from backend.agents.errors import SchemaError
from backend.agents.provider import GeminiProvider
from backend.agents.source import FIXED_PATHS, MAX_FILE_BYTES, MAX_FILES, TEMPLATE_ROOT
from backend.app.engine.contract import Ports, RunContext, VersionRef, VersionSnapshot


CONTRACT_FIXTURES = Path(__file__).resolve().parents[3] / "contracts" / "fixtures"
EVENT_FIXTURE = Path(__file__).with_name("fixtures") / "event_discovery"
RUNNER_PLAN = Path(__file__).resolve().parents[3] / "runner" / "fixtures" / "event-discovery.json"


class CodeGenerationTests(unittest.TestCase):
    def setUp(self):
        self.plan = json.loads((CONTRACT_FIXTURES / "report_passed.json").read_text(encoding="utf-8"))["design_spec"]
        self.test_plan = json.loads(RUNNER_PLAN.read_text(encoding="utf-8"))
        self.ctx = RunContext("run-id", "project-id", "Koyu temalı etkinlik keşfi oluştur.", None, None, "test-model")
        self.provider = create_autospec(GeminiProvider, instance=True)
        self.ports = create_autospec(Ports, instance=True)
        self.ports.save_version.return_value = VersionRef("new-version", 2)
        self.output = {
            "files": [
                {"path": path.relative_to(EVENT_FIXTURE).as_posix(), "content": path.read_text(encoding="utf-8")}
                for path in sorted(EVENT_FIXTURE.rglob("*")) if path.is_file()
            ],
            "entry": "src/main.tsx",
            "summary": "Keşif, etkinlik detayı ve favoriler oluşturuldu.",
            "affected_requirements": ["R1", "R2", "R3", "R4", "R5"],
            "deleted_paths": [],
        }
        self.provider.generate_json.side_effect = lambda **request: request["validate"](self.output)

    def generate(self, **kwargs):
        return generate_version(
            self.ctx, self.plan, self.provider, self.ports, test_plan=self.test_plan, **kwargs,
        )

    def test_first_version_saves_the_full_application_with_the_fixed_template(self):
        self.assertEqual(self.generate(), VersionRef("new-version", 2))

        request = json.loads(self.provider.generate_json.call_args.kwargs["prompt"])
        self.assertEqual(request, {
            "request": self.ctx.prompt, "design_spec": self.plan, "test_plan": self.test_plan,
        })
        saved = self.ports.save_version.call_args.kwargs
        expected = {file["path"]: file["content"] for file in self.output["files"]}
        expected.update({path: (TEMPLATE_ROOT / path).read_bytes().decode("utf-8") for path in FIXED_PATHS})
        self.assertEqual(saved, {
            "files": expected, "plan": self.plan, "summary": self.output["summary"], "base_version_id": None, "round": 0,
            "meta": {"affected_requirements": self.output["affected_requirements"], "deleted_paths": []},
        })

    def test_revision_keeps_unedited_sources_and_records_the_patch_without_mutating_the_base(self):
        previous_files = {
            "src/main.tsx": "import './App'",
            "src/App.tsx": "export const title = 'Eski'",
            "src/unused.ts": "export const unused = true",
            "public/notes.txt": "Earlier public asset",
            "package.json": '{"scripts": {"build": "old custom script"}}',
        }
        original = previous_files.copy()
        self.ctx.base_version = VersionSnapshot("base-id", 1, previous_files, self.plan)
        self.output["files"] = [{"path": "src/App.tsx", "content": "export const title = 'Yeni'"}]
        self.output["deleted_paths"] = ["src/unused.ts"]

        self.generate()

        saved = self.ports.save_version.call_args.kwargs
        self.assertEqual(saved["base_version_id"], "base-id")
        self.assertEqual(saved["files"]["src/App.tsx"], "export const title = 'Yeni'")
        self.assertEqual(saved["files"]["src/main.tsx"], previous_files["src/main.tsx"])
        self.assertEqual(saved["files"]["public/notes.txt"], previous_files["public/notes.txt"])
        self.assertNotIn("src/unused.ts", saved["files"])
        self.assertEqual(saved["meta"]["deleted_paths"], ["src/unused.ts"])
        self.assertEqual(saved["files"]["package.json"], (TEMPLATE_ROOT / "package.json").read_bytes().decode("utf-8"))
        self.assertEqual(previous_files, original)
        request = json.loads(self.provider.generate_json.call_args.kwargs["prompt"])
        self.assertNotIn("package.json", request["previous_files"])

    def test_correction_uses_the_failed_version_and_findings(self):
        self.ctx.base_version = VersionSnapshot("original-id", 1, {}, None)
        failed = VersionSnapshot("failed-id", 2, {"src/main.tsx": "import './App'", "src/App.tsx": "old"}, self.plan)
        self.ports.get_version.return_value = failed
        self.output["files"] = [{"path": "src/App.tsx", "content": "fixed"}]

        self.generate(round_number=1, correction_version_id=failed.id, findings=["R5: kartlar iki sütunda."])

        self.ports.get_version.assert_called_once_with("failed-id")
        saved = self.ports.save_version.call_args.kwargs
        self.assertEqual((saved["base_version_id"], saved["round"]), ("failed-id", 1))
        request = json.loads(self.provider.generate_json.call_args.kwargs["prompt"])
        self.assertEqual(request["previous_files"], failed.files)
        self.assertEqual(request["findings"], ["R5: kartlar iki sütunda."])
        self.assertEqual(request["test_plan"], self.test_plan)

    def test_rejects_protected_or_unsafe_writes_before_saving(self):
        for path in (
            "package.json", "package-lock.json", "vite.config.ts", "tsconfig.json", "index.html",
            "src/package.json", "src/node_modules/react/index.js", "src/../escape.ts", "/src/a.ts",
            "C:/src/a.ts", "src\\a.ts", "src/NUL.ts", "src/.env", "public/assets/app.js",
        ):
            with self.subTest(path=path):
                self.output["files"].append({"path": path, "content": "unsupported"})
                with self.assertRaises(SchemaError):
                    self.generate()
                self.output["files"].pop()
        self.ports.save_version.assert_not_called()

    def test_rejects_external_packages_and_css_framework_imports_before_saving(self):
        cases = (
            ("src/App.tsx", "import { useState } from 'some-package'"),
            ("src/App.tsx", "const module = await import('some-package')"),
            ("src/App.tsx", "const module = require('some-package')"),
            ("src/styles.css", '@import "tailwindcss";'),
            ("src/App.tsx", 'const scriptUrl = "https://cdn.tailwindcss.com";'),
        )
        for path, content in cases:
            with self.subTest(path=path, content=content):
                self.output["files"] = [
                    {"path": "src/main.tsx", "content": "import './App'"},
                    {"path": path, "content": content},
                ]
                with self.assertRaises(SchemaError):
                    self.generate()
        self.ports.save_version.assert_not_called()

    def test_allows_w3_namespace_urls_in_tsx_ts_css_and_svg_sources(self):
        cases = (
            (
                "src/Icon.tsx",
                'export const Icon = () => <svg xmlns="http://www.w3.org/2000/svg" />',
            ),
            (
                "src/icon.ts",
                'document.createElementNS("http://www.w3.org/2000/svg", "svg")',
            ),
            (
                "src/index.css",
                'a { background: url("data:image/svg+xml,<svg xmlns=\'http://www.w3.org/2000/svg\'></svg>"); }',
            ),
            ("public/assets/i.svg", '<svg xmlns="http://www.w3.org/2000/svg"></svg>'),
        )
        for path, content in cases:
            with self.subTest(path=path):
                self.output["files"] = [
                    {"path": "src/main.tsx", "content": "import './Icon'"},
                    {"path": path, "content": content},
                ]
                self.generate()

        self.assertEqual(self.ports.save_version.call_count, len(cases))

    def test_retries_invalid_source_with_feedback_and_saves_clean_second_generation(self):
        def response_with(output):
            response = Mock(status=200)
            response.read.return_value = json.dumps({
                "candidates": [{
                    "finishReason": "STOP",
                    "content": {"parts": [{"text": json.dumps(output)}]},
                }],
            }).encode()
            return response

        provider = GeminiProvider(model_id="test-model", api_key="test-key")
        for path, content, expected_error in (
            ("src/styles/generated.css", '@import "tailwindcss";', "Unsupported CSS package import 'tailwindcss'"),
            (
                "src/data/eventsData.ts",
                'export const image = "https://example.com/event.png";',
                "External URLs are not allowed in generated source",
            ),
        ):
            with self.subTest(path=path), patch("backend.agents.provider.HTTPSConnection") as connection_factory:
                self.ports.save_version.reset_mock()
                invalid_files = [*self.output["files"], {"path": path, "content": content}]
                invalid = self.output | {"files": invalid_files}
                connection = connection_factory.return_value
                connection.getresponse.side_effect = [response_with(invalid), response_with(self.output)]

                version = generate_version(self.ctx, self.plan, provider, self.ports, test_plan=self.test_plan)

                self.assertEqual(version, VersionRef("new-version", 2))
                self.assertEqual(connection.request.call_count, 2)
                retry = json.loads(connection.request.call_args.kwargs["body"])
                feedback = json.loads(retry["contents"][0]["parts"][-1]["text"])["validation_error"]
                self.assertIn(expected_error, feedback)
                self.assertIn(path, feedback)
                self.ports.save_version.assert_called_once()
                self.assertNotIn(path, self.ports.save_version.call_args.kwargs["files"])

    def test_rejects_duplicate_or_conflicting_paths(self):
        for extra_files in (
            ["src/main.tsx"], ["src/components/eventcard.tsx"],
            ["src/Components/Other.tsx"], ["src/conflict.ts", "src/conflict.ts/child.ts"],
        ):
            with self.subTest(paths=extra_files):
                original = self.output["files"]
                self.output["files"] = [*original, *({"path": path, "content": "x"} for path in extra_files)]
                with self.assertRaises(SchemaError):
                    self.generate()
                self.output["files"] = original
        self.ports.save_version.assert_not_called()

    def test_requires_entry_in_the_result_and_known_requirements(self):
        self.output["affected_requirements"] = ["R99"]
        with self.assertRaisesRegex(SchemaError, "unknown requirement"):
            self.generate()
        self.output["affected_requirements"] = []
        self.output["entry"] = "src/App.tsx"
        with self.assertRaisesRegex(SchemaError, "CodeOutput.entry"):
            self.generate()
        self.output["entry"] = "src/main.tsx"
        self.output["files"] = [file for file in self.output["files"] if file["path"] != "src/main.tsx"]
        with self.assertRaisesRegex(SchemaError, "entry file"):
            self.generate()
        self.ports.save_version.assert_not_called()

    def test_rejects_invalid_deletions_and_an_entry_deletion(self):
        self.ctx.base_version = VersionSnapshot("base-id", 1, {"src/main.tsx": "render()", "src/App.tsx": "old"}, None)
        for path, message in (
            ("package-lock.json", "fixed files"), ("src/missing.ts", "previous version"), ("src/App.tsx", "cannot also be written"),
            ("src/main.tsx", "entry file"),
        ):
            with self.subTest(path=path):
                self.output["files"] = [{"path": "src/App.tsx", "content": "updated"}]
                self.output["deleted_paths"] = [path]
                with self.assertRaisesRegex(SchemaError, message):
                    self.generate()
        self.ports.save_version.assert_not_called()

    def test_enforces_snapshot_count_and_utf8_size_limits(self):
        entry = {"path": "src/main.tsx", "content": "render()"}
        self.output["files"] = [entry, *({"path": f"src/file-{i}.ts", "content": "x"} for i in range(MAX_FILES))]
        with self.assertRaisesRegex(SchemaError, "at most 200"):
            self.generate()
        self.output["files"] = [entry, {"path": "src/large.ts", "content": "é" * (MAX_FILE_BYTES // 2 + 1)}]
        with self.assertRaisesRegex(SchemaError, "size limit"):
            self.generate()
        self.output["files"] = [entry, *({"path": f"src/large-{i}.ts", "content": "x" * MAX_FILE_BYTES} for i in range(10))]
        with self.assertRaisesRegex(SchemaError, "size limit"):
            self.generate()
        self.ports.save_version.assert_not_called()
