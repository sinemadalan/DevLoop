import asyncio

import pytest

from app.engine.sandbox import UnavailableSandbox
from app.sandbox import DockerSandbox
from app.worker import run_once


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
    assert run["last_successful_version_id"] is None
    version = run["latest_version_id"]
    assert (await client.get(f"/versions/{version}/files")).status_code == 200
    report = (await client.get(f"/versions/{version}/report")).json()
    assert report["build"]["status"] == "not_run"
    assert report["findings"] == ["FIXTURE MODE — model kullanılmadı"]
    assert all(check["status"] == "not_run" for check in report["checks"])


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
