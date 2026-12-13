import asyncio
from io import BytesIO
from threading import Barrier
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import func, select

from app.models import Asset, Event, Run, RunRequest, Version
from app.services import runs


pytestmark = pytest.mark.anyio


async def create_run(client, project_id, prompt="  Etkinlikleri listele. ", *, key="key", base=None, image=None):
    fields = {"prompt": (None, prompt)}
    if base is not None:
        fields["base_version_id"] = (None, base)
    if image is not None:
        fields["image"] = image
    headers = {"Idempotency-Key": key} if key is not None else {}
    return await client.post(f"/projects/{project_id}/runs", files=fields, headers=headers)


def png_data():
    image = Image.new("RGB", (2000, 1000), color="purple")
    exif = image.getexif()
    exif[274] = 6
    exif[315] = "Example"
    output = BytesIO()
    image.save(output, format="PNG", exif=exif)
    return output.getvalue()


async def test_queued_run_and_first_event(client, project, session_factory):
    response = await create_run(client, project["id"])
    assert response.status_code == 202
    run_id = response.json()["run_id"]
    assert response.json()["status"] == "queued"
    run = (await client.get(f"/runs/{run_id}")).json()
    assert (run["status"], run["round"], run["mode"], run["model_id"]) == ("queued", 0, "mock", "test-model")
    assert run["reference_url"] is None
    assert run["started_at"] is None
    with session_factory() as session:
        event = session.scalar(select(Event).where(Event.run_id == run_id))
        assert (event.seq, event.status, event.round, event.message) == (1, "queued", 0, "queued")
        assert session.scalar(select(RunRequest.prompt)) == "Etkinlikleri listele."
    current = (await client.get("/projects")).json()["items"][0]
    assert current["latest_run_status"] == "queued"
    assert current["updated_at"] > project["updated_at"]


async def test_idempotency_returns_same_run_and_conflicts_on_different_prompt(client, project, session_factory):
    first = await create_run(client, project["id"])
    retry = await create_run(client, project["id"], "Etkinlikleri listele.")
    conflict = await create_run(client, project["id"], "Atölyeleri listele.")
    assert first.status_code == retry.status_code == 202
    assert first.json() == retry.json()
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    with session_factory() as session:
        for model in (Run, RunRequest, Event):
            assert session.scalar(select(func.count()).select_from(model)) == 1


async def test_idempotency_race_keeps_only_the_winning_image(
    client, project, session_factory, settings, monkeypatch,
):
    original_lookup = runs._existing_run
    both_requests_checked = Barrier(2)

    def synchronize_lookup(session, key, digest):
        existing = original_lookup(session, key, digest)
        if existing is None:
            both_requests_checked.wait(timeout=5)
        return existing

    monkeypatch.setattr(runs, "_existing_run", synchronize_lookup)
    data = png_data()
    first, second = await asyncio.gather(
        create_run(client, project["id"], "İlk", image=("same.png", data, "image/png")),
        create_run(client, project["id"], "İkinci", image=("same.png", data, "image/png")),
    )
    assert sorted((first.status_code, second.status_code)) == [202, 409]
    with session_factory() as session:
        asset = session.scalars(select(Asset)).one()
        original = settings.data_dir / asset.relative_path
        assert {path.name for path in original.parent.iterdir()} == {
            original.name, f"{asset.id}.analysis.png"
        }


@pytest.mark.parametrize("prompt", [" ", "a" * 8001])
async def test_invalid_prompt(client, project, prompt):
    response = await create_run(client, project["id"], prompt)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_validation_order(client, project):
    bad_image = ("misleading.png", b"invalid", "image/png")
    assert (await create_run(client, str(uuid4()), "", key=None, image=bad_image)).status_code == 404
    missing_key = await create_run(client, project["id"], "", key=None, image=bad_image)
    assert missing_key.status_code == 422
    assert "Idempotency-Key" in missing_key.json()["error"]["message"]
    blank = await create_run(client, project["id"], "", base=str(uuid4()), image=bad_image)
    assert blank.status_code == 422
    assert "prompt" in blank.json()["error"]["message"]
    missing_base = await create_run(client, project["id"], base=str(uuid4()), image=bad_image)
    assert missing_base.status_code == 404


async def test_oversized_image(client, project, settings):
    response = await create_run(
        client, project["id"], image=("large.png", b"x" * 5_242_881, "image/png")
    )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "IMAGE_TOO_LARGE"
    assert not list(settings.data_dir.rglob("*.png"))


@pytest.mark.parametrize("data", [b"plain text", png_data()[:80]])
async def test_undecodable_image(client, project, data):
    response = await create_run(client, project["id"], image=("image.png", data, "image/png"))
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "UNSUPPORTED_IMAGE"


async def test_reference_is_resized_and_exif_free(client, project, session_factory, settings):
    original = png_data()
    response = await create_run(client, project["id"], image=("../../name.jpg", original, "text/plain"))
    assert response.status_code == 202
    run_id = response.json()["run_id"]
    run = (await client.get(f"/runs/{run_id}")).json()
    assert run["reference_url"] == f"/runs/{run_id}/reference"
    image_response = await client.get(run["reference_url"])
    assert image_response.status_code == 200
    assert image_response.headers["content-type"] == "image/png"
    with Image.open(BytesIO(image_response.content)) as image:
        assert image.size == (784, 1568)
        assert not image.getexif()
    with session_factory() as session:
        asset = session.scalars(select(Asset)).one()
        assert asset.mime == "image/png"
        assert asset.relative_path == f"projects/{project['id']}/assets/{asset.id}.png"
        assert (settings.data_dir / asset.relative_path).read_bytes() == original


async def test_base_version_from_another_project(client, project, queued_run, session_factory):
    other = (await client.post("/projects", json={"name": "Başka proje"})).json()
    version_id = str(uuid4())
    with session_factory.begin() as session:
        session.add(Version(
            id=version_id, project_id=project["id"], run_id=queued_run, number=1,
            summary="Test", source_dir="test", status="passed",
        ))
    conflict = await create_run(
        client, other["id"], key="second", base=version_id, image=("bad.png", b"invalid", "image/png")
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "BASE_VERSION_CONFLICT"
    accepted = await create_run(client, project["id"], key="second", base=version_id)
    assert accepted.status_code == 202
    projects = (await client.get("/projects")).json()["items"]
    assert projects[0]["latest_viewable_version_id"] == version_id
    assert (await client.get(f"/runs/{accepted.json()['run_id']}")).json()["last_successful_version_id"] is None
