from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING
from uuid import uuid4

from .errors import AgentError, SchemaError
from .prompts import TESTER_INSTRUCTIONS, VISUAL_REVIEW_INSTRUCTIONS
from .schemas import JsonObject, validate_design_spec, validate_test_plan

if TYPE_CHECKING:
    from app.engine.contract import RunContext

    from .provider import GeminiProvider
    from .runner import RunnerResult


ASSERTIONS = {"visible", "role", "text", "count", "columns", "no_overlap", "no_overflow", "focus"}
INTEGER_ACTION_MINIMUMS = {"count": 0, "columns": 1}
ACTION_FIELDS = {
    "open": ("route",), "reload": (), "no_overflow": (), "press": ("key",), "role": ("role", "name"),
    **dict.fromkeys(("click", "visible", "focus", "no_overlap"), ("selector",)),
    **dict.fromkeys(INTEGER_ACTION_MINIMUMS, ("selector", "value")),
    **dict.fromkeys(("fill", "select", "text"), ("selector", "value")),
}
NO_ARGUMENT_ACTIONS = {"reload", "no_overflow"}
ACTION_RESPONSE_SCHEMA = {
    "oneOf": [
        {
            "type": "object",
            "properties": {
                "type": {"type": "string", "enum": [kind]},
                **{
                    field: (
                        {"type": "integer", "minimum": INTEGER_ACTION_MINIMUMS[kind]}
                        if field == "value" and kind in INTEGER_ACTION_MINIMUMS
                        else {"type": "string"}
                    )
                    for field in fields
                },
            },
            "required": ["type", *fields],
            "additionalProperties": False,
        }
        for kind, fields in ACTION_FIELDS.items()
    ],
}
TEST_PLAN_RESPONSE_SCHEMA: JsonObject = {
    "type": "object",
    "properties": {
        "checks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "Canonical lowercase UUID4."},
                    "requirement_id": {"type": "string"},
                    "preconditions": {"type": "array", "items": {"type": "string"}},
                    "steps": {"type": "array", "items": {"type": "string"}},
                    "expected": {"type": "string"},
                    "method": {"type": "string", "enum": ["browser", "visual_review"]},
                    "mandatory": {"type": "boolean"},
                    "severity": {"type": "string", "enum": ["blocker", "major", "minor"]},
                    "viewport": {"type": "string", "enum": ["mobile", "desktop"]},
                    "actions": {"type": "array", "items": ACTION_RESPONSE_SCHEMA},
                },
                "required": [
                    "id", "requirement_id", "preconditions", "steps", "expected", "method",
                    "mandatory", "severity", "viewport", "actions",
                ],
                "additionalProperties": False,
            },
        },
    },
    "required": ["checks"],
    "additionalProperties": False,
}
PREVIEW_ROUTE = re.compile(r"#?/(?!/)[^\s\\]*")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MAX_REFERENCE_BYTES = 12 * 1024 * 1024


def _normalize_action(action: object) -> object:
    if not isinstance(action, dict) or "type" in action:
        return action
    kinds = [kind for kind in ACTION_FIELDS if kind in action]
    if len(kinds) != 1:
        return action

    kind = kinds[0]
    value = action[kind]
    if kind in NO_ARGUMENT_ACTIONS:
        return {key: item for key, item in action.items() if key != kind} | {"type": kind}

    normalized = {key: item for key, item in action.items() if key != kind}
    if isinstance(value, dict):
        normalized = value | normalized
    else:
        fields = ACTION_FIELDS[kind]
        if fields:
            normalized.setdefault(fields[0], value)
    normalized["type"] = kind
    return normalized


def _normalize_plan_actions(plan: JsonObject) -> JsonObject:
    """Accept compact single-key model actions and convert them to the runner contract."""
    if not isinstance(plan, dict) or not isinstance(plan.get("checks"), list):
        return plan
    normalized = dict(plan)
    checks = []
    for check in plan["checks"]:
        if isinstance(check, dict) and isinstance(check.get("actions"), list):
            check = dict(check)
            check["actions"] = [_normalize_action(action) for action in check["actions"]]
        checks.append(check)
    normalized["checks"] = checks
    return normalized


def _validate_actions(check: JsonObject) -> None:
    if check["method"] not in ("browser", "visual_review") or check.get("viewport", "desktop") not in ("mobile", "desktop"):
        raise SchemaError("Tester plan has an unsupported method or viewport.")
    actions = check.get("actions")
    if not isinstance(actions, list) or not actions or not check["expected"].strip():
        raise SchemaError("Tester checks must have actions and an observable expectation.")

    types = set()
    for action in actions:
        kind = action.get("type") if isinstance(action, dict) else None
        if not isinstance(kind, str) or kind not in ACTION_FIELDS:
            raise SchemaError("Tester plan has an unsupported browser action.")
        types.add(kind)
        for name in ACTION_FIELDS[kind]:
            value = action.get(name)
            if name == "value" and kind in INTEGER_ACTION_MINIMUMS:
                if type(value) is not int or value < INTEGER_ACTION_MINIMUMS[kind]:
                    raise SchemaError(f"Tester action {kind} requires a valid integer value.")
            elif not isinstance(value, str) or (not value.strip() and (name != "value" or kind == "text")):
                raise SchemaError(f"Tester action {kind} requires a valid {name}.")
        if kind == "open" and not PREVIEW_ROUTE.fullmatch(action["route"]):
            raise SchemaError("Tester navigation must use a route relative to the preview.")
    if check["method"] == "browser" and not types & ASSERTIONS:
        raise SchemaError("A browser check must contain an assertion.")


@dataclass(frozen=True)
class FrozenTestPlan:
    _plan: str
    _changes: str = "[]"

    @classmethod
    def from_plan(cls, plan: JsonObject) -> FrozenTestPlan:
        plan = _normalize_plan_actions(plan)
        for check in validate_test_plan(plan)["checks"]:
            _validate_actions(check)
        return cls(json.dumps(plan, ensure_ascii=False))

    def snapshot(self) -> JsonObject:
        return json.loads(self._plan)

    def expectation_changes(self) -> list[JsonObject]:
        return json.loads(self._changes)

    def correct_expectation(
        self, check_id: str, expected: str, reason: str, *, actions: list[JsonObject],
    ) -> FrozenTestPlan:
        """Explicitly correct an expectation, keeping its original requirement and audit trail."""
        plan = self.snapshot()
        check = next((item for item in plan["checks"] if item["id"] == check_id), None)
        if check is None or not reason.strip() or not expected.strip() or check["expected"] == expected:
            raise SchemaError("Expectation corrections require an existing check, a new expectation and a reason.")
        original = check["expected"]
        check.update(expected=expected, actions=actions)
        updated = self.from_plan(plan)
        changes = {change["check_id"]: change for change in self.expectation_changes()}
        if check_id not in changes:
            changes[check_id] = {
                "check_id": check_id, "requirement_id": check["requirement_id"],
                "original_expected": original, "new_expected": expected, "reason": reason.strip(),
            }
        else:
            change = changes[check_id]
            change["new_expected"] = expected
            change["reason"] += " / " + reason.strip()
        return FrozenTestPlan(updated._plan, json.dumps(list(changes.values()), ensure_ascii=False))


def _test_plan_schema(*, allow_visual_review: bool) -> JsonObject:
    if allow_visual_review:
        return TEST_PLAN_RESPONSE_SCHEMA
    schema = json.loads(json.dumps(TEST_PLAN_RESPONSE_SCHEMA))
    schema["properties"]["checks"]["items"]["properties"]["method"]["enum"] = ["browser"]
    return schema


def plan_tests(ctx: RunContext, design_spec: JsonObject, provider: GeminiProvider) -> FrozenTestPlan:
    """Generate test expectations from the request and design before source generation."""
    spec = validate_design_spec(design_spec)
    requirements = {item["id"]: item for item in spec["requirements"]}
    required = {key for key, value in requirements.items() if value["mandatory"]}

    def validate(plan: JsonObject) -> FrozenTestPlan:
        frozen = FrozenTestPlan.from_plan(plan)
        checks = plan["checks"]
        if any(check["requirement_id"] not in requirements for check in checks):
            raise SchemaError("Tester plan references an unknown requirement.")
        if not required <= {check["requirement_id"] for check in checks if check["mandatory"]}:
            raise SchemaError("Tester plan is missing a mandatory check for a mandatory requirement.")
        return frozen

    prompt = {"request": ctx.prompt, "pages": spec["pages"], "requirements": spec["requirements"], "behavior": spec["behavior"]}
    return provider.generate_json(
        instructions=TESTER_INSTRUCTIONS,
        prompt=json.dumps(prompt, ensure_ascii=False),
        image_path=ctx.image_path,
        response_json_schema=_test_plan_schema(allow_visual_review=ctx.image_path is not None),
        validate=validate,
    )


def build_report(
    ctx: RunContext,
    version_id: str,
    design_spec: JsonObject,
    frozen_plan: FrozenTestPlan,
    result: RunnerResult,
    provider: GeminiProvider,
    *,
    round_number: int = 0,
    mode: str = "real",
) -> tuple[JsonObject, list[tuple[str, bytes, str]]]:
    """Build a v1 Report and the matching bytes for Ports.save_report."""
    if round_number not in range(4) or mode not in ("real", "mock", "recorded"):
        raise ValueError("Invalid report round or mode.")
    test_plan = frozen_plan.snapshot()
    observed = {item["id"]: item for item in result.checks}
    artifacts = {item["id"]: dict(item) for item in result.artifacts}
    artifact_files = list(result.artifact_files)
    blobs = {filename: data for filename, data, kind in artifact_files if kind == "screenshot"}
    screenshots = {key: blobs.get(Path(item["path"]).name) for key, item in artifacts.items() if item["kind"] == "screenshot"}
    findings = list(result.findings)
    checks = []
    reference = _reference_png(ctx.image_path)
    reference_id = None

    for expected in test_plan["checks"]:
        actual = observed.get(expected["id"], {})
        check = {
            **{key: expected[key] for key in ("id", "requirement_id", "expected", "severity")},
            "status": actual.get("status", "not_run"),
            "observed": actual.get("observed", "No runner result was recorded."),
            "evidence_ids": [key for key in actual.get("evidence_ids", []) if key in artifacts],
        }
        if expected["method"] == "visual_review" and check["status"] in ("passed", "review_required"):
            screenshot = next((screenshots[key] for key in check["evidence_ids"] if screenshots.get(key)), None)
            if screenshot is None:
                check.update(status="not_run", observed="No browser screenshot was recorded for visual review.")
            else:
                check["status"] = "review_required"
                if reference is not None:
                    if reference_id is None:
                        reference_id = str(uuid4())
                        artifacts[reference_id] = {"id": reference_id, "kind": "screenshot", "path": "artifacts/reference.png"}
                        artifact_files.append(("reference.png", reference, "screenshot"))
                    check["evidence_ids"].append(reference_id)
                    findings.extend(f"{check['requirement_id']}: {item}" for item in
                                    _compare_visual(provider, expected, reference, screenshot))
                elif ctx.image_path is not None:
                    findings.append(f"{check['requirement_id']}: The normalized reference PNG could not be read.")
        checks.append(check)

    report = {
        "version_id": version_id, "round": round_number, "fix_rounds": round_number,
        "duration_ms": result.duration_ms, "build": dict(result.build), "checks": checks,
        "findings": findings, "artifacts": list(artifacts.values()), "design_spec": design_spec,
        "test_plan": test_plan, "expectation_changes": frozen_plan.expectation_changes(),
        "model_id": ctx.model_id, "mode": mode,
    }
    return report, artifact_files


def _reference_png(path: str | None) -> bytes | None:
    if path is None:
        return None
    try:
        with Path(path).open("rb") as file:
            data = file.read(MAX_REFERENCE_BYTES + 1)
    except OSError:
        return None
    return data if data.startswith(PNG_SIGNATURE) and len(data) <= MAX_REFERENCE_BYTES else None


def _compare_visual(provider: GeminiProvider, check: JsonObject, reference: bytes, screenshot: bytes) -> list[str]:
    def validate(value: JsonObject) -> list[str]:
        findings = value.get("findings")
        if not isinstance(findings, list) or not findings or not all(isinstance(item, str) and item.strip() for item in findings):
            raise SchemaError("Visual comparison requires a list of findings.")
        return findings

    try:
        with TemporaryDirectory(prefix="devloop-visual-") as temporary:
            ref_path = Path(temporary) / "reference.png"
            shot_path = Path(temporary) / "preview.png"
            ref_path.write_bytes(reference)
            shot_path.write_bytes(screenshot)
            prompt = {key: check[key] for key in ("requirement_id", "expected")}
            prompt["viewport"] = check.get("viewport", "desktop")
            return provider.generate_json(
                instructions=VISUAL_REVIEW_INSTRUCTIONS, prompt=json.dumps(prompt, ensure_ascii=False),
                image_path=ref_path, additional_images=(shot_path,), validate=validate,
            )
    except (AgentError, OSError):
        return ["Visual comparison was unavailable. The reference and browser screenshot are attached for review."]
