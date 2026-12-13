from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING

from .developer import generate_version, plan_design
from .errors import AgentError
from .runner import RunnerResult, run_checks
from .tester import FrozenTestPlan, build_report, plan_tests

try:
    from app.engine.contract import RunOutcome
except ModuleNotFoundError:
    from backend.app.engine.contract import RunOutcome

if TYPE_CHECKING:
    from app.engine.contract import Ports, RunContext, RunOutcome, Sandbox

    from .provider import GeminiProvider


MAX_FIX_ROUNDS = 3
DEFAULT_SANDBOX_TIMEOUT_SEC = 300


def run_pipeline(ctx: RunContext, ports: Ports, runner: Sandbox) -> RunOutcome:
    """Run the model-to-report workflow using only the engine Ports contract."""
    from .provider import GeminiProvider

    latest_version_id = None
    last_successful_version_id = None
    round_number = 0
    try:
        provider = GeminiProvider.from_env()
        # The configured provider is authoritative for reports and events.
        effective_ctx = replace(ctx, model_id=provider.model_id)
        return _run(effective_ctx, ports, runner, provider)
    except AgentError as error:
        ports.emit("failed", round_number, str(error), latest_version_id, level="error")
        return RunOutcome(
            "failed", latest_version_id, last_successful_version_id,
            {"code": error.code, "message": str(error)},
        )


def _run(ctx: RunContext, ports: Ports, runner: Sandbox, provider: GeminiProvider) -> RunOutcome:
    latest_version_id = None
    last_successful_version_id = None
    round_number = 0
    current_version_id = None
    try:
        if _cancelled(ports):
            return _terminal(ports, "cancelled", round_number, "Run iptal edildi.", None)

        # Never ask the model for executable source when the isolation boundary is down.
        if not runner.available():
            return _terminal(
                ports, "failed", round_number,
                "Sandbox kullanılamıyor; model kodu çalıştırılmadı.", None,
                code="ISOLATION_UNAVAILABLE",
            )

        ports.emit("planning", 0, "Tasarım ve test planı hazırlanıyor.")
        design_spec = plan_design(ctx, provider)
        if _cancelled(ports):
            return _terminal(ports, "cancelled", 0, "Run iptal edildi.", None)
        frozen_plan = plan_tests(ctx, design_spec, provider)
        if _cancelled(ports):
            return _terminal(ports, "cancelled", 0, "Run iptal edildi.", None)

        for round_number in range(MAX_FIX_ROUNDS + 1):
            if _cancelled(ports):
                return _terminal(ports, "cancelled", round_number, "Run iptal edildi.", latest_version_id)

            if round_number:
                ports.emit("correcting", round_number, f"{round_number}. düzeltme turu başlıyor.", latest_version_id)
            ports.emit("coding", round_number, "Uygulama kaynakları üretiliyor.", latest_version_id)
            version = generate_version(
                ctx, design_spec, provider, ports, test_plan=frozen_plan.snapshot(),
                round_number=round_number,
                correction_version_id=latest_version_id if round_number else None,
                findings=previous_findings if round_number else (),
            )
            latest_version_id = current_version_id = version.id
            if _cancelled(ports):
                ports.set_version_status(version.id, "not_run")
                return _terminal(ports, "cancelled", round_number, "Run iptal edildi.", latest_version_id)

            ports.set_version_status(version.id, "testing")
            ports.emit("testing", round_number, "Build ve kontroller çalıştırılıyor.", version.id)
            snapshot = ports.get_version(version.id)
            timeout_sec = _sandbox_timeout()
            with TemporaryDirectory(prefix="devloop-pipeline-") as temporary:
                result = run_checks(
                    snapshot.files, frozen_plan.snapshot(), runner, Path(temporary),
                    timeout_sec=timeout_sec,
                )
                report, artifacts = build_report(
                    ctx, version.id, design_spec, frozen_plan, result, provider,
                    round_number=round_number,
                )
                if result.build.get("status") == "passed" and result.dist_dir:
                    ports.save_build(version.id, result.dist_dir)
                ports.save_report(version.id, report, artifacts)

            if _cancelled(ports):
                ports.set_version_status(version.id, "not_run")
                return _terminal(ports, "cancelled", round_number, "Run iptal edildi.", latest_version_id)

            if not result.isolation_available:
                ports.set_version_status(version.id, "not_run")
                return _terminal(
                    ports, "failed", round_number, "Sandbox kullanılamıyor; kontroller çalıştırılmadı.",
                    latest_version_id, code="ISOLATION_UNAVAILABLE", last_successful=last_successful_version_id,
                )
            if result.timed_out:
                ports.set_version_status(version.id, "failed")
                return _terminal(
                    ports, "failed", round_number, "Run zaman aşımına uğradı.", latest_version_id,
                    code="RUN_TIMEOUT", last_successful=last_successful_version_id,
                )

            checks_by_id = {check["id"]: check for check in frozen_plan.snapshot()["checks"]}
            failed_mandatory = [
                observed for observed in report["checks"]
                if observed["status"] not in ("passed", "review_required")
                and checks_by_id.get(observed["id"], {}).get("mandatory", False)
            ]
            build_passed = result.build.get("status") == "passed"
            if build_passed and not failed_mandatory:
                if any(observed["status"] == "review_required" for observed in report["checks"]):
                    ports.set_version_status(version.id, "review_required")
                    return _terminal(
                        ports, "failed", round_number,
                        "Görsel kontrol insan incelemesi bekliyor.", latest_version_id,
                        code="REVIEW_REQUIRED", last_successful=last_successful_version_id,
                    )
                ports.set_version_status(version.id, "passed")
                last_successful_version_id = version.id
                return _terminal(
                    ports, "completed", round_number,
                    "Build tamamlandı ve zorunlu kontroller geçti.", latest_version_id,
                    last_successful=last_successful_version_id,
                )

            ports.set_version_status(version.id, "failed")
            previous_findings = _findings(result, report, failed_mandatory)
            if round_number == MAX_FIX_ROUNDS:
                code = "BUILD_FAILED" if not build_passed else "TESTS_FAILED"
                message = "Build başarısız oldu." if not build_passed else "Zorunlu kontroller geçemedi."
                return _terminal(
                    ports, "failed", round_number, message, latest_version_id,
                    code=code, last_successful=last_successful_version_id,
                )

        # The bounded loop always returns from one of its branches.
        return RunOutcome("failed", latest_version_id, last_successful_version_id,
                          {"code": "INTERNAL", "message": "Pipeline beklenmeyen şekilde sonlandı."})
    except AgentError as error:
        if current_version_id is not None:
            ports.set_version_status(current_version_id, "failed")
        return _terminal(
            ports, "failed", round_number, str(error), latest_version_id,
            code=error.code, last_successful=last_successful_version_id,
        )


def _sandbox_timeout() -> int:
    raw = os.environ.get("SANDBOX_TIMEOUT_SEC", str(DEFAULT_SANDBOX_TIMEOUT_SEC))
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_SANDBOX_TIMEOUT_SEC
    return value if value > 0 else DEFAULT_SANDBOX_TIMEOUT_SEC


def _cancelled(ports: Ports) -> bool:
    return ports.is_cancelled()


def _findings(result: RunnerResult, report: dict, failed_checks: list[dict]) -> list[str]:
    findings = list(result.findings)
    if result.build.get("status") != "passed":
        findings.append(f"Build: {result.build.get('logs', 'Build başarısız oldu.')}")
    for check in failed_checks:
        findings.append(
            f"{check['requirement_id']} ({check['id']}): expected {check['expected']}; "
            f"observed {check['observed']}"
        )
    # Preserve tester/report findings, including visual observations useful to a fixer.
    findings.extend(item for item in report.get("findings", []) if item not in findings)
    return findings


def _terminal(
    ports: Ports,
    status: str,
    round_number: int,
    message: str,
    version_id: str | None,
    *,
    code: str | None = None,
    last_successful: str | None = None,
):
    ports.emit(status, round_number, message, version_id, level="error" if status == "failed" else "info")
    error = {"code": code, "message": message} if code else None
    return RunOutcome(status, version_id, last_successful, error)
