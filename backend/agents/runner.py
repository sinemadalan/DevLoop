from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from shutil import copyfile
from tempfile import mkdtemp
from time import monotonic
from typing import TYPE_CHECKING
from uuid import uuid4

from .errors import SchemaError
from .schemas import JsonObject, validate_test_plan
from .source import previous_source, template_files, validate_snapshot

if TYPE_CHECKING:
    from app.engine.contract import Sandbox


DRIVER = Path(__file__).resolve().parents[2] / "runner"
ARTIFACT_NAME = re.compile(r"[a-z0-9-]+\.(png|txt)")
CHECK_STATUSES = {"passed", "failed", "not_run", "review_required"}


@dataclass
class RunnerResult:
    build: dict[str, str]
    checks: list[JsonObject]
    findings: list[str]
    duration_ms: int
    artifacts: list[JsonObject] = field(default_factory=list)
    artifact_files: list[tuple[str, bytes, str]] = field(default_factory=list)
    dist_dir: str | None = None
    isolation_available: bool = True
    timed_out: bool = False


def run_checks(
    files: dict[str, str],
    test_plan: JsonObject,
    sandbox: Sandbox,
    workdir: Path,
    *,
    timeout_sec: int,
) -> RunnerResult:
    """Build and check a source snapshot. The caller owns and cleans workdir."""
    started = monotonic()
    planned = validate_test_plan(test_plan)["checks"]
    if not sandbox.available():
        return _unavailable(planned, started, "Isolation is unavailable.", isolation_available=False)

    if files != (previous_source(files) | template_files()):
        raise SchemaError("Runner source must use the fixed React template files.")
    validate_snapshot(files)

    attempt = Path(mkdtemp(prefix="runner-", dir=workdir))
    # Container runs as unprivileged UID 10001:10001; allow traversal/output creation on Linux hosts.
    attempt.chmod(0o777)
    project = attempt / "project"
    for name, content in files.items():
        path = project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8"))
    driver = attempt / "driver"
    driver.mkdir()
    for name in ("run.mjs", "browser.mjs"):
        copyfile(DRIVER / name, driver / name)
    (driver / "test-plan.json").write_text(json.dumps(test_plan), encoding="utf-8")
    for root_dir in (project, driver):
        root_dir.chmod(0o755)
        for entry in root_dir.rglob("*"):
            entry.chmod(0o755 if entry.is_dir() else 0o644)

    execution = sandbox.run(str(attempt), ["node", "driver/run.mjs"], timeout_sec, env={})
    if execution.timed_out:
        return _unavailable(planned, started, "Sandbox execution timed out.", timed_out=True)
    if execution.exit_code != 0:
        return _unavailable(planned, started, "Sandbox driver failed.", logs=(execution.stderr or execution.stdout)[-32000:])
    try:
        return _read_result(attempt / "output", planned, started)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return _unavailable(planned, started, "Sandbox driver produced invalid output.")


def _unavailable(planned, started, reason, *, logs="", isolation_available=True, timed_out=False) -> RunnerResult:
    return RunnerResult(
        build={"status": "not_run", "logs": logs or reason},
        checks=[_observation(check, "not_run", reason, []) for check in planned],
        findings=[reason],
        duration_ms=int((monotonic() - started) * 1000),
        isolation_available=isolation_available,
        timed_out=timed_out,
    )


def _observation(check, status, observed, evidence_ids):
    return {
        **{key: check[key] for key in ("id", "requirement_id", "expected", "severity")},
        "status": status,
        "observed": observed,
        "evidence_ids": evidence_ids,
    }


def _read_result(output: Path, planned: list[JsonObject], started: float) -> RunnerResult:
    payload = json.loads(_read_file(output, "result.json", 512 * 1024))
    build = payload["build"]
    if build["status"] not in {"passed", "failed", "not_run"} or not isinstance(build["logs"], str):
        raise ValueError("Invalid build result.")
    findings = payload["findings"]
    if not isinstance(findings, list) or not all(isinstance(item, str) for item in findings):
        raise ValueError("Invalid findings.")
    result = RunnerResult(build, [], findings, int((monotonic() - started) * 1000))
    ids = {}
    artifact_names = payload["artifacts"]
    if not isinstance(artifact_names, list):
        raise ValueError("Invalid artifacts.")
    for name in artifact_names:
        if not isinstance(name, str) or not ARTIFACT_NAME.fullmatch(name) or name in ids:
            raise ValueError("Invalid artifact name.")
        data = _read_file(output / "artifacts", name, 8 * 1024 * 1024)
        kind = "screenshot" if name.endswith(".png") else "log"
        ids[name] = str(uuid4())
        result.artifacts.append({"id": ids[name], "kind": kind, "path": f"artifacts/{name}"})
        result.artifact_files.append((name, data, kind))
    checks = payload["checks"]
    if not isinstance(checks, list):
        raise ValueError("Invalid check results.")
    outcomes = {entry["id"]: entry for entry in checks}
    if len(outcomes) != len(checks) or outcomes.keys() != {check["id"] for check in planned}:
        raise ValueError("Invalid check results.")
    for check in planned:
        outcome = outcomes[check["id"]]
        if (outcome["status"] not in CHECK_STATUSES or not isinstance(outcome["observed"], str)
                or not isinstance(outcome["files"], list)):
            raise ValueError("Invalid observation.")
        result.checks.append(_observation(check, outcome["status"], outcome["observed"], [ids[name] for name in outcome["files"]]))
    if build["status"] == "passed":
        dist = output / "dist"
        if dist.is_symlink() or not (dist / "index.html").is_file() or any(p.is_symlink() for p in dist.rglob("*")):
            raise ValueError("Invalid build output.")
        result.dist_dir = str(dist)
    return result


def _read_file(parent: Path, name: str, limit: int) -> bytes:
    path = parent / name
    if parent.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError("Invalid sandbox output file.")
    with path.open("rb") as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ValueError("Sandbox output file exceeded its limit.")
    return data
