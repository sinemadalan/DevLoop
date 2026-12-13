import json
from pathlib import Path

import httpx
import pytest
from pydantic import TypeAdapter

from app.db import init_db
from app.engine.sandbox import UnavailableSandbox
from app.main import create_app
from app.models import Event, Report, Version
from app.schemas import (
    Event as EventPayload,
    Report as ReportPayload,
    VersionBinaryFile,
    VersionFile,
    VersionList,
)
from app.services.events import emit


FIXTURES = Path(__file__).resolve().parents[2] / "contracts" / "fixtures"


def fixture_data(name):
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def test_frozen_v1_fixtures_match_backend_schemas():
    for name, model in (
        ("versions_list", VersionList),
        ("report_passed", ReportPayload),
        ("report_failed", ReportPayload),
        ("version_file_binary", VersionBinaryFile),
        ("version_file_content", VersionFile),
    ):
        data = fixture_data(name)
        assert model.model_validate(data).model_dump(mode="json") == data
    events = fixture_data("events")
    result = TypeAdapter(list[EventPayload]).validate_python(events)
    assert [event.model_dump(mode="json") for event in result] == events


@pytest.mark.anyio
async def test_health_reflects_sandbox_availability(settings):
    class AvailableSandbox(UnavailableSandbox):
        def available(self):
            return True

    settings.pipeline_mode = "real"
    app = create_app(settings, runner=AvailableSandbox())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
        response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "pipeline_mode": "real", "isolation_available": True}


@pytest.mark.anyio
async def test_sqlite_migrates_pre_v1_rows(project, queued_run, session_factory):
    report = fixture_data("report_passed")
    for name in ("test_plan", "expectation_changes", "model_id", "mode", "fix_rounds"):
        del report[name]
    with session_factory.begin() as session:
        version = Version(
            project_id=project["id"], run_id=queued_run, number=1,
            round=1, status="passed", source_dir="example", summary="Legacy version",
        )
        session.add(version)
        session.flush()
        version_id = version.id
        report["version_id"] = version_id
        session.add(Report(version_id=version_id, report_json=report))
        event = emit(session, queued_run, "testing", 1, "testing", version_id)
        event_id = event.id

    engine = session_factory.kw["bind"]
    with engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE versions DROP COLUMN round")
        connection.exec_driver_sql("ALTER TABLE versions DROP COLUMN meta_json")
        connection.exec_driver_sql("ALTER TABLE events DROP COLUMN level")
    init_db(engine)
    init_db(engine)

    with session_factory() as session:
        version = session.get(Version, version_id)
        event = session.get(Event, event_id)
        migrated_report = ReportPayload.model_validate(session.get(Report, version_id).report_json)
        assert version.round == 1 and version.meta_json is None
        assert event.round == 1 and event.level == "info"
        assert migrated_report.fix_rounds == 1
        assert migrated_report.mode == "mock" and migrated_report.model_id == "test-model"
        assert migrated_report.test_plan["checks"][0]["id"] == report["checks"][0]["id"]
