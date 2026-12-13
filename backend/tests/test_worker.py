import asyncio
import os
from time import sleep

import pytest
from sqlalchemy import select

from app import worker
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
    assert {event.round for event in events} == {0}
    assert [e.status for e in events if e.status == "completed"] == ["completed"]
    assert events[-1].status == "completed" and events[-1].version_id == run["latest_version_id"]
    with session_factory() as session:
        version = session.get(Version, run["latest_version_id"])
        assert version.number == 1 and version.status == "not_run"
        assert (settings.data_dir / version.source_dir / "src" / "App.tsx").is_file()
        report = session.get(Report, version.id).report_json
        assert report["round"] == 0
        assert report["findings"] == ["MOCK MODE"]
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


def _unresponsive_child(settings, run_id):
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
    assert [e.status for e in _event_rows(session_factory, queued_run)] == ["queued", "planning", "interrupted"]


def _early_exit(_settings, _run_id):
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
        assert run.started_at is not None and run.heartbeat_at is not None


@pytest.mark.parametrize("available", [False, True])
async def test_real_pipeline_import_and_outcome(
    available, client, project, session_factory, settings, tmp_path, monkeypatch,
):
    agents = tmp_path / "agents"
    agents.mkdir()
    (agents / "__init__.py").touch()
    if available:
        (agents / "pipeline.py").write_text("""
from app.engine.contract import RunOutcome

def run_pipeline(context, ports, runner):
    assert context.prompt == "Gerçek pipeline denemesi"
    ports.emit("coding", 0, "coding")
    version = ports.save_version({"index.html": "<main/>"}, {}, "example", None)
    ports.set_version_status(version.id, "passed")
    ports.emit("completed", 0, "passed", version.id)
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
    await asyncio.to_thread(worker.run_once, session_factory, settings)
    run = await _run_state(client, run_id)
    assert run["mode"] == "real"
    if available:
        assert run["status"] == "completed"
        assert run["latest_version_id"] == run["last_successful_version_id"] is not None
        assert _event_rows(session_factory, run_id)[-1].message == "passed"
    else:
        assert run["status"] == "failed"
        assert run["error"] == {"code": "INTERNAL", "message": "engine not available"}
