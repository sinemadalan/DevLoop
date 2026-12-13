import json
from io import BytesIO
from pathlib import Path, PurePosixPath
from uuid import uuid4
from zipfile import ZipFile

import httpx
import pytest

from app.ports import DbPorts
from app.preview_main import create_app
from app.models import Version


pytestmark = pytest.mark.anyio
FIXTURE = Path(__file__).resolve().parents[2] / "contracts" / "fixtures" / "report_passed.json"


@pytest.fixture
async def versions(session_factory, settings, project, queued_run, tmp_path):
    ports = DbPorts(session_factory, settings.data_dir, queued_run, project["id"])
    report = json.loads(FIXTURE.read_text())
    plan = report["design_spec"] | {"behavior": ["Persisted plan"]}
    first = ports.save_version({"src/App.tsx": "old\n", "public/cover.png": "\x00PNG"},
                               plan, "Initial", None, round=0)
    second = ports.save_version({"src/App.tsx": "new\n"}, plan, "Correction", first.id, round=1)
    ports.set_version_status(first.id, "passed")
    ports.set_version_status(second.id, "failed")
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<main>Preview for DevLoop</main>")
    (dist / "assets" / "app.js").write_text("console.log('ok');")
    (dist / "assets" / "app.css").write_text("body { color: white; }")
    ports.save_build(second.id, str(dist))
    report["version_id"] = second.id
    ports.save_report(second.id, report, [
        ("mobile.png", b"\x89PNG", "screenshot"),
        ("test-log.txt", b"Checks completed", "log"),
    ])
    return first, second, report


async def test_versions_are_newest_first_with_round_and_preview(client, project, versions):
    first, second, _ = versions
    response = await client.get(f"/projects/{project['id']}/versions")
    assert response.status_code == 200
    items = response.json()["items"]
    assert [(item["id"], item["round"], item["preview_available"]) for item in items] == [
        (second.id, 1, True), (first.id, 0, False),
    ]
    projects = (await client.get("/projects")).json()["items"]
    assert projects[0]["latest_viewable_version_id"] == first.id
    assert (await client.get(f"/projects/{uuid4()}/versions")).status_code == 404


async def test_files_list_and_read_text_and_binary(client, versions):
    version, _, _ = versions
    url = f"/versions/{version.id}/files"
    assert (await client.get(url)).json() == {
        "files": [{"path": "public/cover.png", "size": 4}, {"path": "src/App.tsx", "size": 4}]
    }
    assert (await client.get(url, params={"path": "./src//App.tsx"})).json() == {
        "path": "src/App.tsx", "content": "old\n",
    }
    assert (await client.get(url, params={"path": "public/cover.png"})).json() == {
        "path": "public/cover.png", "content": None, "binary": True,
    }


@pytest.mark.parametrize("query", ["../../x", "%2e%2e", "%2e%2e%2f%2e%2e%2fx", "missing.txt", "/src/App.tsx"])
async def test_files_reject_invalid_paths(client, versions, query):
    version, _, _ = versions
    response = await client.get(f"/versions/{version.id}/files?path={query}")
    assert response.status_code == 404 and response.json()["error"]["code"] == "NOT_FOUND"


async def test_report_uses_stored_plan(client, versions):
    first, second, original = versions
    response = await client.get(f"/versions/{second.id}/report")
    assert response.status_code == 200
    assert response.json()["design_spec"]["behavior"] == ["Persisted plan"]
    assert response.json()["checks"] == original["checks"]
    missing = await client.get(f"/versions/{first.id}/report")
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "NOT_FOUND"


async def test_diff_returns_persisted_diff_or_initial_files(client, versions, session_factory):
    first, second, _ = versions
    initial = (await client.get(f"/versions/{first.id}/diff")).json()
    assert initial["base_version_id"] is None
    assert initial["added"] == ["public/cover.png", "src/App.tsx"]
    assert "Binary files" in initial["changes"][0]["unified_diff"]
    assert "+old\n" in initial["changes"][1]["unified_diff"]
    corrected = (await client.get(f"/versions/{second.id}/diff")).json()
    with session_factory() as session:
        assert corrected == session.get(Version, second.id).diff_json


async def test_artifacts_require_own_version_and_set_safe_headers(client, versions):
    first, second, report = versions
    for item, media, payload in zip(report["artifacts"], ["image/png", "text/plain"], [b"\x89PNG", b"Checks completed"]):
        artifact_id = item["id"]
        response = await client.get(f"/versions/{second.id}/artifacts/{artifact_id}")
        assert response.status_code == 200 and response.content == payload
        assert response.headers["content-type"].startswith(media)
        assert response.headers["content-disposition"].startswith("inline;")
        assert response.headers["x-content-type-options"] == "nosniff"
        assert (await client.get(f"/versions/{first.id}/artifacts/{artifact_id}")).status_code == 404
    assert (await client.get(f"/versions/{second.id}/artifacts/{uuid4()}")).status_code == 404


@pytest.mark.parametrize("suffix", ["files", "report", "diff", f"artifacts/{uuid4()}", "preview", "export"])
async def test_version_routes_return_404_for_unknown_version(client, suffix):
    response = await client.get(f"/versions/{uuid4()}/{suffix}")
    assert response.status_code == 404 and response.json()["error"]["code"] == "NOT_FOUND"


async def test_preview_redirect_and_unavailable(client, settings, versions):
    first, second, _ = versions
    response = await client.get(f"/versions/{second.id}/preview")
    assert response.status_code == 307
    assert response.headers["location"] == f"{settings.preview_origin}/v/{second.id}/"
    missing = await client.get(f"/versions/{first.id}/preview")
    assert missing.status_code == 409 and missing.json()["error"]["code"] == "PREVIEW_NOT_READY"


async def test_preview_serves_dist_and_spa_with_security_headers(settings, versions):
    first, second, _ = versions
    app = create_app(settings)
    async with app.router.lifespan_context(app), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=settings.preview_origin,
    ) as preview:
        url = f"/v/{second.id}"
        page = await preview.get(f"{url}/", headers={"Cookie": "session=incoming"})
        assert page.status_code == 200 and page.text == "<main>Preview for DevLoop</main>"
        assert page.headers["content-security-policy"] == (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
            "frame-ancestors http://localhost:5173; form-action 'self'; base-uri 'self'"
        )
        assert page.headers["x-content-type-options"] == "nosniff"
        assert page.headers["referrer-policy"] == "no-referrer"
        assert "set-cookie" not in page.headers
        assert "access-control-allow-origin" not in page.headers
        for resource, content in (("app.js", "console.log('ok');"), ("app.css", "body { color: white; }")):
            asset = await preview.get(f"{url}/assets/{resource}", headers={"Origin": "null"})
            assert asset.status_code == 200 and asset.text == content
            assert asset.headers["access-control-allow-origin"] == "*"
            assert "access-control-allow-credentials" not in asset.headers
        fallback = await preview.get(f"{url}/events/5")
        assert fallback.status_code == 200 and fallback.content == page.content
        for path in (f"{url}/missing.js", f"{url}/%2e%2e/index.html", f"/v/{uuid4()}/", f"/v/{first.id}/"):
            assert (await preview.get(path)).status_code == 404


async def test_export_contains_safe_source_and_metadata(client, project, queued_run, settings, versions):
    first, second, _ = versions
    source = settings.data_dir / "versions" / second.id / "src"
    source.chmod(0o755)
    for filename in (".env", ".env.production", "credential.pem", "credential.key", "node_modules/a.js", "dist/a.js"):
        path = source / filename
        path.parent.mkdir(exist_ok=True)
        path.write_text("excluded")
    (source / "DEVLOOP_VERSION.json").write_text("untrusted metadata")
    (source / "outside.txt").symlink_to(settings.data_dir / "outside.txt")

    response = await client.get(f"/versions/{second.id}/export")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/zip"
    assert response.headers["content-disposition"] == 'attachment; filename="devloop-etkinlikler-v2-failed.zip"'
    with ZipFile(BytesIO(response.content)) as archive:
        assert set(archive.namelist()) == {"src/App.tsx", "README.md", "DEVLOOP_VERSION.json"}
        assert all(not PurePosixPath(name).is_absolute() and ".." not in PurePosixPath(name).parts
                   for name in archive.namelist())
        assert b"npm ci && npm run build" in archive.read("README.md")
        metadata = json.loads(archive.read("DEVLOOP_VERSION.json"))
        assert metadata == {
            "project_id": project["id"], "version_id": second.id, "number": 2, "round": 1,
            "status": "failed", "base_version_id": first.id, "created_at": metadata["created_at"],
            "model_id": "test-model", "mode": "mock",
        }
        assert metadata["created_at"].endswith("Z")
