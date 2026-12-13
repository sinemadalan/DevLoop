from datetime import datetime
from uuid import UUID

import httpx
import pytest

from app.config import Settings
from app.engine.sandbox import UnavailableSandbox
from app.main import create_app


pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client(tmp_path):
    settings = Settings(
        _env_file=None,
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        data_dir=tmp_path,
    )
    app = create_app(settings, runner=UnavailableSandbox())

    @app.get("/test/server-error")
    def raise_server_error():
        raise RuntimeError("private exception detail")

    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            yield client


async def test_health(client):
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "pipeline_mode": "fake", "isolation_available": False}


async def test_create_project(client):
    response = await client.post("/projects", json={"name": "  Koyu tema  "})
    assert response.status_code == 201

    project = response.json()
    assert UUID(project["id"]).version == 4
    assert project["name"] == "Koyu tema"
    assert project["created_at"] == project["updated_at"]
    assert project["created_at"].endswith("Z")
    assert datetime.fromisoformat(project["created_at"]).utcoffset().total_seconds() == 0
    assert project["latest_run_status"] is None
    assert project["latest_viewable_version_id"] is None


async def test_list_projects_by_updated_at(client):
    assert (await client.get("/projects")).json() == {"items": []}
    older = await client.post("/projects", json={"name": "Eski proje"})
    newer = await client.post("/projects", json={"name": "Yeni proje"})

    response = await client.get("/projects")
    assert response.status_code == 200
    assert response.json() == {"items": [newer.json(), older.json()]}


@pytest.mark.parametrize("name", ["", "   ", "a" * 101])
async def test_invalid_project_name(client, name):
    response = await client.post("/projects", json={"name": name})
    assert response.status_code == 422
    error = response.json()["error"]
    assert set(error) == {"code", "message", "run_id"}
    assert error["code"] == "VALIDATION_ERROR"
    assert error["message"].startswith("name:")
    assert error["run_id"] is None


async def test_http_error_envelope(client):
    response = await client.get("/missing")
    assert response.status_code == 404
    assert response.json() == {
        "error": {"code": "NOT_FOUND", "message": "Not Found", "run_id": None}
    }


async def test_server_error_envelope(client):
    response = await client.get("/test/server-error")
    assert response.status_code == 500
    assert response.json() == {
        "error": {"code": "INTERNAL", "message": "Internal server error.", "run_id": None}
    }
