from __future__ import annotations

import json
from collections.abc import Sequence
from typing import TYPE_CHECKING

from .errors import SchemaError
from .prompts import CODE_GENERATION_INSTRUCTIONS, DEVELOPER_INSTRUCTIONS
from .schemas import CodeOutput, JsonObject, validate_code_output, validate_design_spec
from .source import apply_code_output, previous_source, template_files, validate_application_imports

if TYPE_CHECKING:
    from app.engine.contract import Ports, RunContext, VersionRef

    from .provider import GeminiProvider


CODE_OUTPUT_RESPONSE_SCHEMA: JsonObject = {
    "type": "object",
    "properties": {
        "files": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
                "additionalProperties": False,
            },
        },
        "entry": {"type": "string"},
        "summary": {"type": "string"},
        "affected_requirements": {"type": "array", "items": {"type": "string"}},
        "deleted_paths": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["files", "entry", "summary", "affected_requirements", "deleted_paths"],
    "additionalProperties": False,
}


def plan_design(ctx: RunContext, provider: GeminiProvider) -> JsonObject:
    """Produce the full DesignSpec for a new app or a revision."""
    planning_input: JsonObject = {"request": ctx.prompt}
    base = ctx.base_version
    if base is not None:
        planning_input["base_version"] = {"plan": base.plan, "files": base.files}

    def validate(plan: JsonObject) -> JsonObject:
        plan = validate_design_spec(plan)
        if ctx.image_path is not None:
            return plan
        if base is None:
            if plan["visual"]["observed"]:
                raise SchemaError("DesignSpec.visual.observed must be empty without a reference image.")
            return plan

        base_visual = (base.plan or {}).get("visual")
        base_observed = base_visual.get("observed") if isinstance(base_visual, dict) else None
        observed = []
        if isinstance(base_observed, list) and all(isinstance(item, str) for item in base_observed):
            observed = base_observed.copy()
        return plan | {"visual": plan["visual"] | {"observed": observed}}

    return provider.generate_json(
        instructions=DEVELOPER_INSTRUCTIONS,
        prompt=json.dumps(planning_input, ensure_ascii=False),
        image_path=ctx.image_path,
        validate=validate,
    )


def generate_version(
    ctx: RunContext,
    plan: JsonObject,
    provider: GeminiProvider,
    ports: Ports,
    *,
    test_plan: JsonObject,
    round_number: int = 0,
    correction_version_id: str | None = None,
    findings: Sequence[str] = (),
) -> VersionRef:
    """Generate and save a complete source snapshot for the requested round."""
    if round_number not in range(4) or (round_number > 0) != (correction_version_id is not None):
        raise ValueError("Correction rounds 1–3 must specify the version being corrected.")
    base = ctx.base_version if correction_version_id is None else ports.get_version(correction_version_id)
    base_files = previous_source(base.files) if base is not None else {}
    fixed_files = template_files()
    requirement_ids = {item["id"] for item in validate_design_spec(plan)["requirements"]}
    if base is not None and base.plan is not None:
        requirement_ids.update(item["id"] for item in base.plan.get("requirements", []))

    prompt: JsonObject = {"request": ctx.prompt, "design_spec": plan, "test_plan": test_plan}
    if base is not None:
        prompt["previous_files"] = base_files
    if correction_version_id is not None:
        prompt["findings"] = list(findings)

    def validate(value: JsonObject) -> tuple[CodeOutput, dict[str, str]]:
        output = validate_code_output(value)
        if set(output.affected_requirements) - requirement_ids:
            raise SchemaError("CodeOutput references an unknown requirement ID.")
        files = apply_code_output(output, base_files, fixed_files)
        validate_application_imports(files)
        return output, files

    output, files = provider.generate_json(
        instructions=CODE_GENERATION_INSTRUCTIONS,
        prompt=json.dumps(prompt, ensure_ascii=False),
        response_json_schema=CODE_OUTPUT_RESPONSE_SCHEMA,
        validate=validate,
    )
    return ports.save_version(
        files=files,
        plan=plan,
        summary=output.summary,
        base_version_id=base.id if base is not None else None,
        round=round_number,
        meta={"affected_requirements": output.affected_requirements, "deleted_paths": output.deleted_paths},
    )
