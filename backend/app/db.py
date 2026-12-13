from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import create_engine, event, inspect, select, update
from sqlalchemy.engine import Connection, Engine, make_url
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from .config import REPO_ROOT
from .models import Base, Report, Run, TestResult, Version


SQLITE_ADDED_COLUMNS = {
    "runs": {
        "latest_version_id": "VARCHAR(36) REFERENCES versions(id)",
        "last_successful_version_id": "VARCHAR(36) REFERENCES versions(id)",
    },
    "versions": {
        "round": "INTEGER NOT NULL DEFAULT 0",
        "meta_json": "JSON",
    },
    "events": {"level": "VARCHAR(5) NOT NULL DEFAULT 'info'"},
}


def build_engine(database_url: str) -> Engine:
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite":
        return create_engine(url)

    in_memory = url.database in (None, "", ":memory:") or url.query.get("mode") == "memory"
    if not in_memory and url.query.get("uri") != "true":
        database_path = REPO_ROOT / url.database
        database_path.parent.mkdir(parents=True, exist_ok=True)
        url = url.set(database=str(database_path))

    engine = create_engine(
        url,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool if in_memory else None,
    )

    @event.listens_for(engine, "connect")
    def enable_sqlite_pragmas(connection, _connection_record) -> None:
        cursor = connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
        finally:
            cursor.close()

    return engine


def init_db(engine: Engine) -> None:
    with engine.begin() as connection:
        if engine.dialect.name == "sqlite":
            connection.exec_driver_sql("BEGIN IMMEDIATE")
        Base.metadata.create_all(connection)
        if engine.dialect.name == "sqlite":
            upgrade_sqlite_schema(connection)


def upgrade_sqlite_schema(connection: Connection) -> None:
    inspector = inspect(connection)
    if inspector.get_pk_constraint("test_results")["constrained_columns"] == ["id"]:
        rekey_test_results(connection)
    upgrade_reports = False
    for table, additions in SQLITE_ADDED_COLUMNS.items():
        existing = {column["name"] for column in inspector.get_columns(table)}
        for column, definition in additions.items():
            if column not in existing:
                connection.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
                if (table, column) == ("versions", "round"):
                    upgrade_reports = True

    if not upgrade_reports:
        return
    connection.exec_driver_sql("""
        UPDATE versions SET round = COALESCE(
            (SELECT json_extract(report_json, '$.round') FROM reports WHERE version_id = versions.id),
            (SELECT round FROM events WHERE version_id = versions.id ORDER BY seq LIMIT 1),
            0
        )
    """)
    reports = connection.execute(
        select(Report.version_id, Report.report_json, Run.model_id, Run.mode, Version.round)
        .select_from(Report)
        .join(Version, Version.id == Report.version_id)
        .join(Run, Run.id == Version.run_id)
    ).all()
    for version_id, report, model_id, mode, round_number in reports:
        report.setdefault("test_plan", {"checks": [
            {key: check[key] for key in ("id", "requirement_id", "expected", "severity")}
            for check in report.get("checks", [])
        ]})
        report.setdefault("expectation_changes", [])
        report.setdefault("model_id", model_id)
        report.setdefault("mode", mode)
        report.setdefault("fix_rounds", round_number)
        connection.execute(
            update(Report.__table__).where(Report.version_id == version_id).values(report_json=report)
        )


def rekey_test_results(connection: Connection) -> None:
    """Move test_results from a global check-ID key to a per-version key."""
    table = TestResult.__table__
    connection.exec_driver_sql("ALTER TABLE test_results RENAME TO test_results_v1")
    for index in table.indexes:
        connection.exec_driver_sql(f"DROP INDEX IF EXISTS {index.name}")
    table.create(connection)
    columns = ", ".join(column.name for column in table.columns)
    connection.exec_driver_sql(f"INSERT INTO test_results ({columns}) SELECT {columns} FROM test_results_v1")
    connection.exec_driver_sql("DROP TABLE test_results_v1")


def begin_immediate(session: Session) -> None:
    session.connection().exec_driver_sql("BEGIN IMMEDIATE")


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.session_factory() as session:
        yield session


DatabaseSession = Annotated[Session, Depends(get_session)]
