import asyncio
from datetime import UTC, datetime
import json
import os
from time import sleep

from pydantic import SecretStr
import pytest
from sqlalchemy import select

from app import worker
from app.engine.contract import SandboxResult
from app.engine.sandbox import UnavailableSandbox
from app.models import Event, Report, Run, TestResult as Result, Version


pytestmark = pytest.mark.anyio


async def _run_state(client, run_id):
    result = await client.get(f"/runs/{run_id}")
    assert result.status_code == 200
    return result.json()


def _event_rows(session_factory, run_id):
    with session_factory() as session:
        return list(session.scalars(select(Event).where(Event.run_id == run_id).order_by(Event.seq)))


async def test_fake_pipeline_completes_and_persists_one_terminal_event(
    client, queued_run, session_factory, settings,
):
    assert await asyncio.to_thread(worker.run_once, session_factory, settings) == queued_run
    run = await _run_state(client, queued_run)
    assert run["status"] == "completed"
    assert run["round"] == 0
    assert run["started_at"] and run["finished_at"]
    assert run["last_successful_version_id"] is None
    events = _event_rows(session_factory, queued_run)
    assert [event.seq for event in events] == list(range(1, len(events) + 1))
    assert {(event.round, event.level) for event in events} == {(0, "info")}
    assert [e.status for e in events if e.status == "completed"] == ["completed"]
    assert events[-1].status == "completed" and events[-1].version_id == run["latest_version_id"]
    with session_factory() as session:
        version = session.get(Version, run["latest_version_id"])
        assert version.number == 1 and version.status == "not_run"
        assert (settings.data_dir / version.source_dir / "src" / "App.tsx").is_file()
        report = session.get(Report, version.id).report_json
        assert report["round"] == 0
        assert report["findings"] == ["MOCK MODE"]
        assert report["fix_rounds"] == 0
        assert report["mode"] == "mock" and report["model_id"] == "test-model"
        assert report["expectation_changes"] == []
        assert report["test_plan"]["checks"][0]["id"] == report["checks"][0]["id"]
        assert session.scalar(select(Result.status)) == "not_run"
    repeated_cancel = await client.post(f"/runs/{queued_run}/cancel")
    assert repeated_cancel.status_code == 202 and repeated_cancel.json() == run
    assert len(_event_rows(session_factory, queued_run)) == len(events)


async def test_cancel_queued_run(client, queued_run, session_factory, settings):
    response = await client.post(f"/runs/{queued_run}/cancel")
    assert response.status_code == 202
    assert response.json()["status"] == "cancelled"
    assert response.json()["finished_at"] is not None
    assert response.json()["started_at"] is None
    assert worker.run_once(session_factory, settings) is None
    assert [event.status for event in _event_rows(session_factory, queued_run)] == ["queued", "cancelled"]


def _unresponsive_child(settings, run_id, _runner):
    workspace = settings.data_dir / "tmp" / run_id
    workspace.mkdir(parents=True)
    (workspace / "pid").write_text(str(os.getpid()))
    sleep(30)


async def test_active_cancel_terminates_child(client, queued_run, session_factory, settings, monkeypatch):
    monkeypatch.setattr(worker, "run_child", _unresponsive_child)
    running = asyncio.create_task(asyncio.to_thread(worker.run_once, session_factory, settings))
    pid_file = settings.data_dir / "tmp" / queued_run / "pid"
    try:
        async with asyncio.timeout(5):
            while not pid_file.is_file() or not pid_file.stat().st_size:
                await asyncio.sleep(0.05)
        pid = int(pid_file.read_text())
        response = await client.post(f"/runs/{queued_run}/cancel")
        assert response.status_code == 202 and response.json()["status"] == "planning"
        assert _event_rows(session_factory, queued_run)[-1].message == "cancel requested"
    finally:
        await running
    assert (await _run_state(client, queued_run))["status"] == "cancelled"
    assert _event_rows(session_factory, queued_run)[-1].status == "cancelled"
    assert not pid_file.parent.exists()
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


async def test_worker_timeout(client, queued_run, session_factory, settings, monkeypatch):
    monkeypatch.setattr(worker, "run_child", _unresponsive_child)
    settings.run_timeout_sec = 1
    await asyncio.to_thread(worker.run_once, session_factory, settings)
    run = await _run_state(client, queued_run)
    assert run["status"] == "failed" and run["error"]["code"] == "RUN_TIMEOUT"
    assert _event_rows(session_factory, queued_run)[-1].status == "failed"
    assert not (settings.data_dir / "tmp" / queued_run).exists()


async def test_worker_restart_marks_active_run_interrupted(client, queued_run, session_factory, settings):
    assert worker.claim_next(session_factory) == queued_run
    assert worker.recover_interrupted(session_factory, settings) == 1
    assert worker.recover_interrupted(session_factory, settings) == 0
    run = await _run_state(client, queued_run)
    assert run["status"] == "interrupted" and run["error"]["code"] == "INTERRUPTED"
    assert run["finished_at"] is not None
    assert [e.status for e in _event_rows(session_factory, queued_run)] == ["queued", "interrupted"]


async def test_worker_ended_run_leaves_no_version_testing(client, project, queued_run, session_factory, settings):
    assert worker.claim_next(session_factory) == queued_run
    with session_factory.begin() as session:
        for number, status in ((1, "failed"), (2, "testing")):
            session.add(Version(
                project_id=project["id"], run_id=queued_run, number=number, round=number - 1,
                status=status, source_dir=f"v{number}", summary="Pilot round",
            ))
    assert worker.recover_interrupted(session_factory, settings) == 1
    with session_factory() as session:
        statuses = session.scalars(select(Version.status).where(Version.run_id == queued_run).order_by(Version.number))
        assert list(statuses) == ["failed", "not_run"]


def _early_exit(_settings, _run_id, _runner):
    os._exit(7)


async def test_unexpected_child_exit_becomes_internal_error(client, queued_run, session_factory, settings, monkeypatch):
    monkeypatch.setattr(worker, "run_child", _early_exit)
    await asyncio.to_thread(worker.run_once, session_factory, settings)
    run = await _run_state(client, queued_run)
    assert run["status"] == "failed" and run["error"]["code"] == "INTERNAL"


async def test_concurrent_claims_pick_the_queued_run_once(queued_run, session_factory):
    results = await asyncio.gather(
        asyncio.to_thread(worker.claim_next, session_factory),
        asyncio.to_thread(worker.claim_next, session_factory),
    )
    assert results.count(queued_run) == 1 and results.count(None) == 1
    with session_factory() as session:
        run = session.get(Run, queued_run)
        assert run.started_at is not None and run.heartbeat_at is None
    assert [e.status for e in _event_rows(session_factory, queued_run)] == ["queued"]


class _AvailableSandbox:
    def available(self):
        return True

    def isolation_info(self):
        return {"available": True}

    def run(self, workdir, cmd, timeout_sec, env=None):
        return SandboxResult(0, "", "", False)


@pytest.mark.parametrize(("available", "isolated"), [(False, False), (True, True), (True, False)])
async def test_real_pipeline_import_and_outcome(
    available, isolated, client, project, session_factory, settings, tmp_path, monkeypatch,
):
    agents = tmp_path / "agents"
    agents.mkdir()
    (agents / "__init__.py").touch()
    if available:
        (agents / "pipeline.py").write_text("""
from uuid import uuid4

from app.engine.contract import RunOutcome

def run_pipeline(context, ports, runner):
    assert context.prompt == "Gerçek pipeline denemesi"
    ports.emit("coding", 0, "coding", level="warn")
    plan = {
        "pages": [], "components": [], "data": {}, "visual": {"observed": [], "decisions": []},
        "behavior": [], "assumptions": [], "file_plan": ["index.html"],
        "requirements": [{"id": "R1", "description": "The page is visible.", "mandatory": True}],
    }
    version = ports.save_version({"index.html": "<main/>"}, plan, "example", None, round=0)
    if not runner.available():
        check = {
            "id": str(uuid4()), "requirement_id": "R1", "expected": "The page is visible.",
            "observed": "Sandbox isolation is unavailable.", "status": "not_run",
            "severity": "major", "evidence_ids": [],
        }
        ports.save_report(version.id, {
            "version_id": version.id, "round": 0, "duration_ms": 0,
            "build": {"status": "not_run", "logs": "Sandbox isolation is unavailable."},
            "checks": [check], "findings": [], "artifacts": [], "design_spec": plan,
            "test_plan": {}, "expectation_changes": [], "model_id": context.model_id,
            "mode": "real", "fix_rounds": 0,
        }, [])
        ports.set_version_status(version.id, "not_run")
        return RunOutcome("failed", version.id, None, {
            "code": "ISOLATION_UNAVAILABLE", "message": "Sandbox isolation is unavailable.",
        })
    ports.set_version_status(version.id, "passed")
    ports.emit("completed", 0, "passed", version.id, level="warn")
    return RunOutcome("completed", version.id, version.id, None)
""")
    monkeypatch.syspath_prepend(str(tmp_path))
    settings.pipeline_mode = "real"
    accepted = await client.post(
        f"/projects/{project['id']}/runs",
        headers={"Idempotency-Key": "real-test"},
        files={"prompt": (None, "Gerçek pipeline denemesi")},
    )
    assert accepted.status_code == 202
    run_id = accepted.json()["run_id"]
    runner = _AvailableSandbox() if isolated else UnavailableSandbox()
    await asyncio.to_thread(worker.run_once, session_factory, settings, runner)
    run = await _run_state(client, run_id)
    assert run["mode"] == "real"
    if isolated:
        assert run["status"] == "completed"
        assert run["latest_version_id"] == run["last_successful_version_id"] is not None
        assert _event_rows(session_factory, run_id)[-1].message == "passed"
        assert [event.level for event in _event_rows(session_factory, run_id)[-2:]] == ["warn", "warn"]
    elif not available:
        assert run["status"] == "failed"
        assert run["error"] == {"code": "INTERNAL", "message": "engine not available"}
    else:
        assert run["status"] == "failed"
        assert run["error"]["code"] == "ISOLATION_UNAVAILABLE"
        assert run["latest_version_id"] is not None
        with session_factory() as session:
            version = session.get(Version, run["latest_version_id"])
            assert version.status == "not_run"
            report = session.get(Report, version.id).report_json
            assert report["build"]["status"] == "not_run"
            assert report["checks"][0]["status"] == "not_run"
        assert _event_rows(session_factory, run_id)[-1].level == "error"


async def test_worker_emits_planning_after_silent_child(client, queued_run, session_factory, settings, monkeypatch):
    monkeypatch.setattr(worker, "run_child", _unresponsive_child)
    monkeypatch.setattr(worker, "CANCEL_GRACE_SECONDS", 0.1)
    monkeypatch.setattr(worker, "POLL_SECONDS", 0.1)
    run = asyncio.create_task(asyncio.to_thread(worker.run_once, session_factory, settings))
    try:
        async with asyncio.timeout(9):
            while len(_event_rows(session_factory, queued_run)) == 1:
                await asyncio.sleep(0.05)
        events = _event_rows(session_factory, queued_run)
        assert [event.status for event in events] == ["queued", "planning"]
        state = await _run_state(client, queued_run)
        started = datetime.fromisoformat(state["started_at"]).astimezone(UTC).replace(tzinfo=None)
        assert (events[-1].timestamp - started).total_seconds() >= 5
    finally:
        await client.post(f"/runs/{queued_run}/cancel")
        await run


async def test_real_pipeline_sees_settings_from_dotenv(
    client, project, session_factory, settings, tmp_path, monkeypatch,
):
    """.env values reach the engine, which reads os.environ, only in the run child."""
    agents = tmp_path / "agents"
    agents.mkdir()
    (agents / "__init__.py").touch()
    seen = tmp_path / "seen.json"
    (agents / "pipeline.py").write_text(f"""
import json, os

from app.engine.contract import RunOutcome

def run_pipeline(context, ports, runner):
    names = ("MODEL_PROVIDER", "MODEL_ID", "MODEL_API_KEY", "PROVIDER_TIMEOUT_SEC", "RUN_TIMEOUT_SEC", "SANDBOX_TIMEOUT_SEC")
    with open({str(seen)!r}, "w") as handle:
        json.dump({{name: os.environ.get(name) for name in names}}, handle)
    return RunOutcome("failed", None, None, {{"code": "INTERNAL", "message": "probe"}})
""")
    monkeypatch.syspath_prepend(str(tmp_path))
    for name in ("MODEL_PROVIDER", "MODEL_ID", "MODEL_API_KEY", "PROVIDER_TIMEOUT_SEC", "RUN_TIMEOUT_SEC", "SANDBOX_TIMEOUT_SEC"):
        monkeypatch.delenv(name, raising=False)
    settings.pipeline_mode = "real"
    settings.model_provider = "gemini"
    settings.model_api_key = SecretStr("test-only-key")
    settings.provider_timeout_sec = 7
    settings.sandbox_timeout_sec = 11
    accepted = await client.post(
        f"/projects/{project['id']}/runs",
        headers={"Idempotency-Key": "real-env"},
        files={"prompt": (None, "Ortam denemesi")},
    )
    run_id = accepted.json()["run_id"]
    await asyncio.to_thread(worker.run_once, session_factory, settings, _AvailableSandbox())
    assert json.loads(seen.read_text()) == {
        "MODEL_PROVIDER": "gemini", "MODEL_ID": "test-model", "MODEL_API_KEY": "test-only-key",
        "PROVIDER_TIMEOUT_SEC": "7", "RUN_TIMEOUT_SEC": "30", "SANDBOX_TIMEOUT_SEC": "11",
    }
    assert "MODEL_API_KEY" not in os.environ
    run = await _run_state(client, run_id)
    assert "test-only-key" not in json.dumps(run)


def test_engine_environment_omits_unset_values(settings):
    assert worker.engine_environment(settings) == {
        "MODEL_ID": "test-model", "PROVIDER_TIMEOUT_SEC": "600", "RUN_TIMEOUT_SEC": "30",
        "SANDBOX_TIMEOUT_SEC": "300",
    }
    settings.model_thinking_level = "medium"
    assert worker.engine_environment(settings)["MODEL_THINKING_LEVEL"] == "medium"


async def test_run_once_creates_sandbox_with_run_ttl(
    client, project, session_factory, settings, monkeypatch,
):
    captured = {}

    class RecordingSandbox(worker.DockerSandbox):
        def __init__(self, run_id=None, **kwargs):
            captured["run_id"] = run_id
            captured["kwargs"] = kwargs
            super().__init__(run_id, **kwargs)

        def kill_run(self) -> None:
            return None

    class DummyProcess:
        pid = None
        def __init__(self, target=None, args=()):
            captured["target"] = target
            captured["args"] = args
        def start(self): pass
        def join(self, timeout=None): pass
        def is_alive(self): return False
        def close(self): pass

    class DummyContext:
        Process = DummyProcess

    monkeypatch.setattr(worker, "DockerSandbox", RecordingSandbox)
    monkeypatch.setattr(worker.multiprocessing, "get_context", lambda _mode: DummyContext())
    settings.pipeline_mode = "fixture"
    accepted = await client.post(
        f"/projects/{project['id']}/runs",
        headers={"Idempotency-Key": "ttl-check"},
        files={"prompt": (None, "TTL kontrolü")},
    )
    run_id = accepted.json()["run_id"]
    await asyncio.to_thread(worker.run_once, session_factory, settings)
    assert captured["run_id"] == run_id
    assert captured["kwargs"] == {
        "availability_ttl": worker.RUN_SANDBOX_TTL_SEC,
        "unavailable_ttl": worker.RUN_SANDBOX_TTL_SEC,
    }
    assert isinstance(captured["args"][2], RecordingSandbox)
