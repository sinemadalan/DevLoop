import json
from typing import Any
from uuid import UUID

from .errors import SchemaError


JsonObject = dict[str, Any]


def _reject_constant(_constant: str) -> None:
    raise SchemaError("Model output contains a non-JSON constant.")


def decode_json_object(text: str) -> JsonObject:
    try:
        value = json.loads(text, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        raise SchemaError("Model output is not valid JSON.") from None
    if not isinstance(value, dict):
        raise SchemaError("Model output must be a JSON object.")
    return value


def _require_fields(value: object, fields: dict[str, type], location: str) -> None:
    if not isinstance(value, dict):
        raise SchemaError(f"{location} must be an object.")
    for name, expected_type in fields.items():
        if not isinstance(value.get(name), expected_type):
            raise SchemaError(f"{location}.{name} is missing or has the wrong type.")


def _require_strings(items: list[object], location: str) -> None:
    if any(not isinstance(item, str) for item in items):
        raise SchemaError(f"{location} must contain only strings.")


def validate_design_spec(value: JsonObject) -> JsonObject:
    """Validate the Developer plan against the v1 DesignSpec fields."""
    _require_fields(value, {
        "pages": list,
        "components": list,
        "data": dict,
        "visual": dict,
        "behavior": list,
        "assumptions": list,
        "requirements": list,
        "file_plan": list,
    }, "DesignSpec")

    for field in ("components", "behavior", "assumptions", "file_plan"):
        _require_strings(value[field], f"DesignSpec.{field}")

    visual = value["visual"]
    _require_fields(visual, {"observed": list, "decisions": list}, "DesignSpec.visual")
    _require_strings(visual["observed"], "DesignSpec.visual.observed")
    _require_strings(visual["decisions"], "DesignSpec.visual.decisions")

    for page in value["pages"]:
        _require_fields(page, {"route": str, "purpose": str, "actions": list}, "DesignSpec.pages[]")
        _require_strings(page["actions"], "DesignSpec.pages[].actions")

    requirement_ids = set()
    for requirement in value["requirements"]:
        _require_fields(requirement, {"id": str, "description": str, "mandatory": bool}, "DesignSpec.requirements[]")
        requirement_id = requirement["id"]
        if not requirement_id.strip() or requirement_id in requirement_ids:
            raise SchemaError("DesignSpec requirement IDs must be non-empty and unique.")
        requirement_ids.add(requirement_id)
    return value


def validate_test_plan(value: JsonObject) -> JsonObject:
    """Validate the Tester output used to execute browser checks."""
    _require_fields(value, {"checks": list}, "TestPlan")
    check_ids = set()
    for check in value["checks"]:
        _require_fields(check, {
            "id": str,
            "requirement_id": str,
            "preconditions": list,
            "steps": list,
            "expected": str,
            "method": str,
            "mandatory": bool,
            "severity": str,
        }, "TestPlan.checks[]")
        _require_strings(check["preconditions"], "TestPlan.checks[].preconditions")
        _require_strings(check["steps"], "TestPlan.checks[].steps")
        try:
            check_id = UUID(check["id"])
        except ValueError:
            raise SchemaError("TestPlan check IDs must be UUID4 strings.") from None
        if check_id.version != 4 or str(check_id) != check["id"] or check_id in check_ids:
            raise SchemaError("TestPlan check IDs must be unique UUID4 strings.")
        if check["severity"] not in ("blocker", "major", "minor"):
            raise SchemaError("TestPlan check severity is invalid.")
        check_ids.add(check_id)
    return value
