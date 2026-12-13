import asyncio
from contextlib import asynccontextmanager
import json
import os
import shutil
from socket import socket
import sqlite3
import subprocess
import sys
from tempfile import TemporaryFile

import httpx
import pytest
from sqlalchemy.engine import make_url


pytestmark = pytest.mark.anyio
TERMINAL = {"completed", "failed", "cancelled", "interrupted"}


@asynccontextmanager
async def process(env, *args):
    with TemporaryFile(mode="w+t") as log:
        child = subprocess.Popen([sys.executable, *args], env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            yield child
        except Exception:
            log.seek(0)
            print(log.read())
            raise
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    await asyncio.to_thread(child.wait, 8)
                except subprocess.TimeoutExpired:
                    child.kill()
                    await asyncio.to_thread(child.wait)
            else:
                await asyncio.to_thread(child.wait)


def settings_env(settings):
    return os.environ | {
        "DATABASE_URL": settings.database_url, "DATA_DIR": str(settings.data_dir),
        "PIPELINE_MODE": "fake", "RUN_TIMEOUT_SEC": str(settings.run_timeout_sec),
    }


async def until(check, *, timeout=12):
    async with asyncio.timeout(timeout):
        while True:
            value = await check()
            if value is not None:
                return value
            await asyncio.sleep(0.04)


@asynccontextmanager
async def live_server(settings, app):
    with socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    async with process(settings_env(settings), "-m", "uvicorn", app, "--port", str(port)) as child:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as client:
            async def ready():
                assert child.poll() is None, "Uvicorn exited before serving requests."
                try:
                    return await client.get("/health")
                except httpx.ConnectError:
                    return None
            await until(ready)
            yield client


@pytest.fixture
async def api(settings):
    async with live_server(settings, "app.main:app") as client:
        yield client


@pytest.fixture
async def project_id(api):
    response = await api.post("/projects", json={"name": "Senaryo E"})
    assert response.status_code == 201
    return response.json()["id"]


async def submit(api, project_id, key="scenario-e", prompt="Etkinlikleri listele.", **fields):
    files = {"prompt": (None, prompt)} | fields
    return await api.post(f"/projects/{project_id}/runs", headers={"Idempotency-Key": key}, files=files)


async def await_state(api, run_id, states):
    async def lookup():
        result = (await api.get(f"/runs/{run_id}")).raise_for_status().json()
        return result if result["status"] in states else None
    return await until(lookup)


async def await_absent(path):
    async def missing():
        return True if not path.exists() else None
    await until(missing)


@pytest.mark.parametrize(
    ("fields", "prompt", "code", "error"),
    [
        ({"image": ("broken.png", b"not an image", "image/png")}, "geçerli", 415, "UNSUPPORTED_IMAGE"),
        ({"image": ("large.png", b"x" * (5 * 1024 * 1024 + 1), "image/png")}, "geçerli", 413, "IMAGE_TOO_LARGE"),
        ({}, "   ", 422, "VALIDATION_ERROR"),
    ],
    ids=["invalid-image-415", "oversized-image-413", "empty-prompt-422"],
)
async def test_e_rejects_invalid_submission(api, project_id, fields, prompt, code, error):
    result = await submit(api, project_id, prompt=prompt, **fields)
    assert result.status_code == code and result.json()["error"]["code"] == error
    print(f"E invalid submission → HTTP {code} {error}")


async def test_e_idempotency_single_run_and_conflict(api, project_id, settings):
    first, second = await asyncio.gather(submit(api, project_id), submit(api, project_id))
    assert first.status_code == second.status_code == 202 and first.json() == second.json()
    database = make_url(settings.database_url).database
    with sqlite3.connect(database) as connection:
        assert connection.execute("SELECT count(*) FROM runs").fetchone() == (1,)
    conflict = await submit(api, project_id, prompt="Farklı payload")
    assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    print("E idempotency → 202 + 202, tek run; farklı payload → 409 IDEMPOTENCY_CONFLICT")


async def test_e_active_cancel_cleans_workspace_and_containers(api, project_id, settings):
    run_id = (await submit(api, project_id)).raise_for_status().json()["run_id"]
    workspace = settings.data_dir / "tmp" / run_id
    async with process(settings_env(settings), "-m", "app.worker"):
        await await_state(api, run_id, {"testing"})
        assert workspace.is_dir()
        response = await api.post(f"/runs/{run_id}/cancel")
        assert response.status_code == 202
        assert (await await_state(api, run_id, TERMINAL))["status"] == "cancelled"
        await await_absent(workspace)
    if shutil.which("docker"):
        result = await asyncio.to_thread(
            subprocess.run, ["docker", "ps", "-aq", "--filter", f"name=devloop-{run_id}"],
            capture_output=True, text=True, timeout=5,
        )
        if result.returncode == 0:
            assert not result.stdout.strip()
    print("E aktif iptal → cancelled; tmp silindi, run'a ait container kalmadı.")


async def test_e_worker_run_timeout(api, project_id, settings):
    run_id = (await submit(api, project_id)).raise_for_status().json()["run_id"]
    settings.run_timeout_sec = 1
    async with process(settings_env(settings), "-m", "app.worker"):
        terminal = await await_state(api, run_id, TERMINAL)
        assert terminal["status"] == "failed" and terminal["error"]["code"] == "RUN_TIMEOUT"
        await await_absent(settings.data_dir / "tmp" / run_id)
    print("E RUN_TIMEOUT_SEC=1 → failed RUN_TIMEOUT")


async def events(response):
    assert response.status_code == 200
    async for line in response.aiter_lines():
        if line.startswith("data: "):
            yield json.loads(line[6:])


async def test_e_sse_real_disconnect_and_last_event_id(api, project_id, settings):
    run_id = (await submit(api, project_id)).raise_for_status().json()["run_id"]
    url = f"/runs/{run_id}/events"
    async with process(settings_env(settings), "-m", "app.worker"):
        prefix = []
        async with api.stream("GET", url) as response:
            async for event in events(response):
                prefix.append(event)
                if event["status"] == "planning":
                    break
        assert [e["status"] for e in prefix] == ["queued", "planning"]
        async with api.stream("GET", url, headers={"Last-Event-ID": str(prefix[-1]["seq"])}) as response:
            resumed = [event async for event in events(response)]
        assert resumed[-1]["status"] == "completed"
        assert all(event["status"] != "planning" for event in resumed)
        seqs = [event["seq"] for event in prefix + resumed]
        assert seqs == list(range(1, len(seqs) + 1))
    print(f"E SSE → Last-Event-ID={prefix[-1]['seq']}, seq={seqs}, completed")


async def test_e_worker_sigkill_and_restart_interrupts_run(api, project_id, settings):
    run_id = (await submit(api, project_id)).raise_for_status().json()["run_id"]
    async with process(settings_env(settings), "-m", "app.worker") as worker:
        await await_state(api, run_id, {"coding"})
        worker.kill()
        assert await asyncio.to_thread(worker.wait) == -9
    async with process(settings_env(settings), "-m", "app.worker"):
        run = await await_state(api, run_id, TERMINAL)
        assert run["status"] == "interrupted" and run["error"]["code"] == "INTERRUPTED"
        await await_absent(settings.data_dir / "tmp" / run_id)
    print("E worker SIGKILL (-9) + restart → interrupted INTERRUPTED")


async def test_e_cross_project_base_and_traversal_rejected(api, project_id, settings):
    run_id = (await submit(api, project_id)).raise_for_status().json()["run_id"]
    async with process(settings_env(settings), "-m", "app.worker"):
        completed = await await_state(api, run_id, TERMINAL)
    assert completed["status"] == "completed"
    version_id = completed["latest_version_id"]
    other = (await api.post("/projects", json={"name": "Diğer proje"})).raise_for_status().json()["id"]
    conflict = await submit(api, other, key="cross-project", base_version_id=(None, version_id))
    assert conflict.status_code == 409 and conflict.json()["error"]["code"] == "BASE_VERSION_CONFLICT"
    attempts = [
        f"/versions/{version_id}/files?path=../../x",
        f"/versions/{version_id}/artifacts/%2e%2e",
        "/versions/%2e%2e/export",
    ]
    for url in attempts:
        assert (await api.get(url)).status_code == 404
    async with live_server(settings, "app.preview_main:app") as preview:
        assert (await preview.get(f"/v/{version_id}/%2e%2e/index.html")).status_code == 404
    print("E farklı proje base → 409 BASE_VERSION_CONFLICT; files/artifacts/preview/export traversal → 404")
