from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy import UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    type_annotation_map = {datetime: DateTime(timezone=True)}


def new_id() -> str:
    return str(uuid4())


def utc_now() -> datetime:
    return datetime.now(UTC)


class Project(Base):
    __tablename__ = "projects"
    __table_args__ = (Index("ix_projects_updated_at_id", "updated_at", "id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(default=utc_now, onupdate=utc_now)


class Asset(Base):
    __tablename__ = "assets"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    mime: Mapped[str]
    relative_path: Mapped[str]
    size: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(default=utc_now)


class RunRequest(Base):
    __tablename__ = "requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"), index=True)
    prompt: Mapped[str] = mapped_column(Text)
    asset_id: Mapped[str | None] = mapped_column(ForeignKey("assets.id"), index=True)
    base_version_id: Mapped[str | None] = mapped_column(ForeignKey("versions.id"), index=True)
    idempotency_key: Mapped[str] = mapped_column(unique=True)
    payload_hash: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(default=utc_now)


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (Index("ix_runs_project_id_created_at", "project_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    request_id: Mapped[str] = mapped_column(ForeignKey("requests.id"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    status: Mapped[str] = mapped_column(index=True)
    round: Mapped[int] = mapped_column(Integer, default=0)
    error_code: Mapped[str | None]
    error_message: Mapped[str | None] = mapped_column(Text)
    model_id: Mapped[str | None]
    mode: Mapped[str]
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(default=utc_now)
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    heartbeat_at: Mapped[datetime | None]
    latest_version_id: Mapped[str | None] = mapped_column(ForeignKey("versions.id"))
    last_successful_version_id: Mapped[str | None] = mapped_column(ForeignKey("versions.id"))


class Version(Base):
    __tablename__ = "versions"
    __table_args__ = (UniqueConstraint("project_id", "number"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id"))
    number: Mapped[int]
    round: Mapped[int] = mapped_column(Integer, server_default="0")
    base_version_id: Mapped[str | None] = mapped_column(ForeignKey("versions.id"), index=True)
    summary: Mapped[str] = mapped_column(Text)
    source_dir: Mapped[str]
    status: Mapped[str]
    plan_json: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    meta_json: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    diff_json: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(default=utc_now)


class TestResult(Base):
    __tablename__ = "test_results"

    # Check IDs come from the frozen test plan, so every round's version reuses them.
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    version_id: Mapped[str] = mapped_column(ForeignKey("versions.id"), primary_key=True, index=True)
    requirement_id: Mapped[str]
    expected: Mapped[str] = mapped_column(Text)
    observed: Mapped[str] = mapped_column(Text)
    status: Mapped[str]
    severity: Mapped[str]
    evidence_ids_json: Mapped[list[str]] = mapped_column(JSON)


class Artifact(Base):
    __tablename__ = "artifacts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    version_id: Mapped[str] = mapped_column(ForeignKey("versions.id"), index=True)
    kind: Mapped[str]
    path: Mapped[str]


class Report(Base):
    __tablename__ = "reports"

    version_id: Mapped[str] = mapped_column(ForeignKey("versions.id"), primary_key=True)
    report_json: Mapped[dict] = mapped_column(JSON)


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (UniqueConstraint("run_id", "seq"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"))
    seq: Mapped[int]
    timestamp: Mapped[datetime] = mapped_column(default=utc_now)
    status: Mapped[str]
    round: Mapped[int]
    message: Mapped[str] = mapped_column(Text)
    level: Mapped[str] = mapped_column(String(5), server_default="info")
    version_id: Mapped[str | None] = mapped_column(ForeignKey("versions.id"), index=True)
