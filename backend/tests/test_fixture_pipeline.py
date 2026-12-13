import asyncio
from pathlib import Path

import pytest

from app.engine.contract import SandboxResult
from app.engine.sandbox import UnavailableSandbox
from app.sandbox import DockerSandbox
from app.worker import claim_next, run_child, run_once


pytestmark = pytest.mark.anyio


async def submit(client, project_id, key, prompt, base=None):
    fields = {"prompt": (None, prompt)}
    if base is not None:
        fields["base_version_id"] = (None, base)
    result = await client.post(f"/projects/{project_id}/runs", files=fields, headers={"Idempotency-Key": key})
    assert result.status_code == 202
    return result.json()["run_id"]


async def test_fixture_without_sandbox_keeps_source_and_report(client, project, settings, session_factory):
    settings.pipeline_mode = "fixture"
    run_id = await submit(client, project["id"], "no-sandbox", "Etkinlik keşfi")
    await asyncio.to_thread(run_once, session_factory, settings, UnavailableSandbox())
    run = (await client.get(f"/runs/{run_id}")).json()
    assert run["mode"] == "recorded" and run["model_id"] is None
    assert run["status"] == "failed" and run["error"]["code"] == "ISOLATION_UNAVAILABLE"
    assert "No sandbox runner configured." in run["error"]["message"]
    assert run["last_successful_version_id"] is None
    version = run["latest_version_id"]
    assert (await client.get(f"/versions/{version}/files")).status_code == 200
    report = (await client.get(f"/versions/{version}/report")).json()
    assert report["build"]["status"] == "not_run"
    assert report["findings"] == ["FIXTURE MODE — model kullanılmadı"]
    assert all(check["status"] == "not_run" for check in report["checks"])


async def test_worker_refreshes_negative_sandbox_cache_before_build(client, project, settings, session_factory, monkeypatch):
    settings.pipeline_mode = "fixture"
    run_id = await submit(client, project["id"], "recover-ready", "Etkinlik keşfi")
    sandbox = DockerSandbox(run_id, availability_ttl=30, unavailable_ttl=5)
    probes = iter([(None, "daemon_unreachable"), ("sha256:ready", None)])
    monkeypatch.setattr(sandbox, "_probe", lambda: next(probes))

    def build(directory, cmd, timeout_sec, env=None):
        dist = Path(directory) / "dist"
        dist.mkdir()
        (dist / "index.html").write_text("<main>Test preview</main>")
        return SandboxResult(0, "vite build", "", False)

    monkeypatch.setattr(sandbox, "run", build)
    assert not sandbox.available()
    assert claim_next(session_factory) == run_id
    run_child(settings, run_id, sandbox)
    run = (await client.get(f"/runs/{run_id}")).json()
    assert run["status"] == "completed" and run["error"] is None


async def test_fixture_run_reports_missing_docker_cli(client, project, settings, session_factory, tmp_path, monkeypatch):
    settings.pipeline_mode = "fixture"
    monkeypatch.setenv("PATH", str(tmp_path))
    run_id = await submit(client, project["id"], "no-docker-cli", "Etkinlik keşfi")
    await asyncio.to_thread(run_once, session_factory, settings)
    run = (await client.get(f"/runs/{run_id}")).json()
    assert run["status"] == "failed"
    assert run["error"] == {
        "code": "ISOLATION_UNAVAILABLE",
        "message": "Sandbox isolation is unavailable. [docker_cli_missing] Docker CLI not found in PATH.",
    }


async def test_fixture_run_reports_unreachable_daemon(client, project, settings, session_factory, monkeypatch):
    settings.pipeline_mode = "fixture"
    run_id = await submit(client, project["id"], "daemon-down", "Etkinlik keşfi")
    sandbox = DockerSandbox(run_id)
    monkeypatch.setattr(sandbox, "_probe", lambda: (None, "daemon_unreachable"))
    assert claim_next(session_factory) == run_id
    run_child(settings, run_id, sandbox)
    run = (await client.get(f"/runs/{run_id}")).json()
    assert run["error"] == {
        "code": "ISOLATION_UNAVAILABLE",
        "message": "Sandbox isolation is unavailable. [daemon_unreachable] Docker daemon did not respond to `docker info`.",
    }


async def test_fixture_badge_build_and_diff(client, project, settings, session_factory):
    if not await asyncio.to_thread(DockerSandbox().available):
        pytest.skip("Docker runner image is unavailable.")
    settings.pipeline_mode = "fixture"
    first_id = await submit(client, project["id"], "first-fixture", "Etkinlik keşfi")
    await asyncio.to_thread(run_once, session_factory, settings)
    first = (await client.get(f"/runs/{first_id}")).json()
    assert first["status"] == "completed"

    variant_id = await submit(client, project["id"], "badge-fixture", "Tarih rozeti ekle", first["latest_version_id"])
    await asyncio.to_thread(run_once, session_factory, settings)
    variant = (await client.get(f"/runs/{variant_id}")).json()
    assert variant["status"] == "completed" and variant["last_successful_version_id"] is None
    version_id = variant["latest_version_id"]
    diff = (await client.get(f"/versions/{version_id}/diff")).json()
    assert diff["base_version_id"] == first["latest_version_id"]
    assert diff["modified"] == ["src/dateBadge.ts"]
    assert "+export const showDateBadge = true;" in diff["changes"][0]["unified_diff"]
    report = (await client.get(f"/versions/{version_id}/report")).json()
    assert report["mode"] == "recorded" and report["build"]["status"] == "passed"
    assert "vite build" in report["build"]["logs"]
    assert all(check["status"] == "not_run" for check in report["checks"])
    versions = (await client.get(f"/projects/{project['id']}/versions")).json()["items"]
    assert [version["status"] for version in versions] == ["not_run", "not_run"]
    assert all(version["preview_available"] for version in versions)
