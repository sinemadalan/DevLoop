import httpx
import pytest

from app.config import Settings
from app.main import create_app


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def settings(tmp_path):
    return Settings(
        _env_file=None,
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        data_dir=tmp_path / "data",
        pipeline_mode="fake",
        model_id="test-model",
        run_timeout_sec=30,
    )


@pytest.fixture
async def test_app(settings):
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        yield app


@pytest.fixture
async def client(test_app):
    transport = httpx.ASGITransport(app=test_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


@pytest.fixture
def session_factory(test_app):
    return test_app.state.session_factory


@pytest.fixture
async def project(client):
    response = await client.post("/projects", json={"name": "Etkinlikler"})
    assert response.status_code == 201
    return response.json()


@pytest.fixture
async def queued_run(client, project):
    response = await client.post(
        f"/projects/{project['id']}/runs",
        headers={"Idempotency-Key": "first"},
        files={"prompt": (None, "Etkinlik listesi oluştur.")},
    )
    assert response.status_code == 202
    return response.json()["run_id"]
