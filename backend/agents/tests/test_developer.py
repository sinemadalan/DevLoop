import json
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import create_autospec

from backend.agents.developer import plan_design
from backend.agents.errors import SchemaError
from backend.agents.prompts import DEVELOPER_INSTRUCTIONS
from backend.agents.provider import GeminiProvider
from backend.app.engine.contract import RunContext, VersionSnapshot


FIXTURES = Path(__file__).resolve().parents[3] / "contracts" / "fixtures"


class DeveloperPlanningTests(unittest.TestCase):
    def setUp(self):
        self.plan = json.loads((FIXTURES / "report_passed.json").read_text(encoding="utf-8"))["design_spec"]
        self.provider = create_autospec(GeminiProvider, instance=True)
        self.provider.generate_json.side_effect = lambda **request: request["validate"](self.plan)

    def test_first_plan_uses_the_original_request_and_returns_the_full_design_spec(self):
        prompt = "Koyu temalı etkinlik keşfi oluştur. Mobilde kartlar tek sütun olsun."
        ctx = RunContext("run-id", "project-id", prompt, None, None, "test-model")

        plan = plan_design(ctx, self.provider)

        request = self.provider.generate_json.call_args.kwargs
        self.assertEqual(request["instructions"], DEVELOPER_INSTRUCTIONS)
        self.assertEqual(json.loads(request["prompt"]), {"request": prompt})
        self.assertIsNone(request["image_path"])
        self.assertEqual([page["route"] for page in plan["pages"]], ["/discover", "/events/:id", "/favorites"])
        self.assertEqual([req["id"] for req in plan["requirements"]], ["R1", "R2", "R3", "R4", "R5"])

    def test_revision_supplies_the_previous_plan_and_sources_and_forwards_the_image(self):
        previous_plan = deepcopy(self.plan)
        previous_plan["visual"]["observed"] = ["Önceki görselde açık bir arka plan var."]
        files = {"src/App.tsx": "export default function App() { return <h1>Etkinlikler</h1>; }"}
        snapshot = VersionSnapshot("version-id", 1, files, previous_plan)
        prompt = "Kartlara tarih rozeti ekle ve favorileri koru."
        ctx = RunContext("run-id", "project-id", prompt, "reference.png", snapshot, "test-model")
        self.plan["visual"]["observed"] = ["Koyu arka plan görülüyor."]
        self.plan["requirements"].append({"id": "R6", "description": "Kartta tarih rozeti görünür.", "mandatory": True})

        plan = plan_design(ctx, self.provider)

        request = self.provider.generate_json.call_args.kwargs
        self.assertEqual(request["image_path"], "reference.png")
        self.assertEqual(json.loads(request["prompt"]), {
            "request": prompt,
            "base_version": {"plan": previous_plan, "files": files},
        })
        self.assertEqual(plan["requirements"][:-1], previous_plan["requirements"])
        self.assertEqual(plan["requirements"][-1]["id"], "R6")
        self.assertEqual(plan["visual"]["observed"], ["Koyu arka plan görülüyor."])

    def test_revision_without_new_image_keeps_base_observations_and_new_decisions(self):
        previous_plan = deepcopy(self.plan)
        previous_plan["visual"]["observed"] = ["Referansta etkinlik kartları var."]
        original = deepcopy(previous_plan)
        snapshot = VersionSnapshot("version-id", 1, {}, previous_plan)
        ctx = RunContext("run-id", "project-id", "Kartları güncelle.", None, snapshot, "test-model")
        self.plan["visual"] = {"observed": ["Yeni gözlem."], "decisions": ["Kartlara tarih ekle."]}

        plan = plan_design(ctx, self.provider)

        self.assertEqual(plan["visual"], {
            "observed": original["visual"]["observed"], "decisions": ["Kartlara tarih ekle."],
        })
        self.assertEqual(self.plan["visual"]["observed"], ["Yeni gözlem."])
        self.assertIsNot(plan["visual"]["observed"], previous_plan["visual"]["observed"])
        self.assertEqual(previous_plan, original)

    def test_revision_still_provides_sources_when_the_base_has_no_plan(self):
        snapshot = VersionSnapshot("version-id", 1, {"index.html": "<h1>Welcome</h1>"}, None)
        ctx = RunContext("run-id", "project-id", "Başlığı değiştir.", None, snapshot, "test-model")
        self.plan["visual"]["observed"] = ["Dayanağı olmayan gözlem."]

        plan = plan_design(ctx, self.provider)

        request = self.provider.generate_json.call_args.kwargs
        self.assertEqual(json.loads(request["prompt"])["base_version"], {"plan": None, "files": snapshot.files})
        self.assertEqual(plan["visual"]["observed"], [])

    def test_plan_rejects_reference_observations_when_no_image_was_supplied(self):
        ctx = RunContext("run-id", "project-id", "Etkinlik keşfi oluştur.", None, None, "test-model")
        self.plan["visual"]["observed"] = ["Koyu arka plan görülüyor."]

        with self.assertRaisesRegex(SchemaError, "without a reference image"):
            plan_design(ctx, self.provider)
