from __future__ import annotations

import json
from typing import TYPE_CHECKING

from .errors import SchemaError
from .prompts import DEVELOPER_INSTRUCTIONS
from .schemas import JsonObject, validate_design_spec

if TYPE_CHECKING:
    from app.engine.contract import RunContext

    from .provider import GeminiProvider


def plan_design(ctx: RunContext, provider: GeminiProvider) -> JsonObject:
    """Produce the full DesignSpec for a new app or a revision."""
    planning_input: JsonObject = {"request": ctx.prompt}
    if ctx.base_version is not None:
        base = ctx.base_version
        planning_input["base_version"] = {"plan": base.plan, "files": base.files}

    def validate(plan: JsonObject) -> JsonObject:
        plan = validate_design_spec(plan)
        if ctx.image_path is None and plan["visual"]["observed"]:
            raise SchemaError("DesignSpec.visual.observed must be empty without a reference image.")
        return plan

    return provider.generate_json(
        instructions=DEVELOPER_INSTRUCTIONS,
        prompt=json.dumps(planning_input, ensure_ascii=False),
        image_path=ctx.image_path,
        validate=validate,
    )
