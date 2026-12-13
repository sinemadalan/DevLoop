from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import (
    UUID4,
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    NonNegativeInt,
    PositiveInt,
    StringConstraints,
)

from .engine.contract import EventLevel


def as_utc(value: datetime) -> datetime:
    # SQLite returns UTC timestamps without a timezone.
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


UtcTimestamp = Annotated[datetime, AfterValidator(as_utc)]
RoundNumber = Annotated[int, Field(ge=0, le=3)]
RunMode = Literal["real", "mock", "recorded"]
TestPlan = dict[str, JsonValue]


class RunStatus(StrEnum):
    QUEUED = "queued"
    PLANNING = "planning"
    CODING = "coding"
    TESTING = "testing"
    CORRECTING = "correcting"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    INTERRUPTED = "interrupted"


TERMINAL_RUN_STATUSES = (
    RunStatus.COMPLETED,
    RunStatus.FAILED,
    RunStatus.CANCELLED,
    RunStatus.INTERRUPTED,
)


class RunErrorCode(StrEnum):
    PROVIDER_TIMEOUT = "PROVIDER_TIMEOUT"
    RUN_TIMEOUT = "RUN_TIMEOUT"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"
    PROVIDER_ERROR = "PROVIDER_ERROR"
    SCHEMA_ERROR = "SCHEMA_ERROR"
    BUILD_FAILED = "BUILD_FAILED"
    TESTS_FAILED = "TESTS_FAILED"
    ISOLATION_UNAVAILABLE = "ISOLATION_UNAVAILABLE"
    INTERRUPTED = "INTERRUPTED"
    INTERNAL = "INTERNAL"


class VersionStatus(StrEnum):
    CREATED = "created"
    TESTING = "testing"
    PASSED = "passed"
    FAILED = "failed"
    REVIEW_REQUIRED = "review_required"
    NOT_RUN = "not_run"


class CheckStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    NOT_RUN = "not_run"
    REVIEW_REQUIRED = "review_required"


class Severity(StrEnum):
    BLOCKER = "blocker"
    MAJOR = "major"
    MINOR = "minor"


class ErrorDetail(BaseModel):
    code: str
    message: str
    run_id: UUID4 | None


class ErrorResponse(BaseModel):
    error: ErrorDetail


class Health(BaseModel):
    status: Literal["ok"]
    pipeline_mode: Literal["fake", "real"]
    isolation_available: bool


class ProjectCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class Project(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID4
    name: str
    created_at: UtcTimestamp
    updated_at: UtcTimestamp
    latest_run_status: RunStatus | None = None
    latest_viewable_version_id: UUID4 | None = None


class ProjectList(BaseModel):
    items: list[Project]


class RunAccepted(BaseModel):
    run_id: UUID4
    status: Literal["queued"]


class RunError(BaseModel):
    code: RunErrorCode
    message: str


class Run(BaseModel):
    id: UUID4
    project_id: UUID4
    status: RunStatus
    round: RoundNumber
    latest_version_id: UUID4 | None
    last_successful_version_id: UUID4 | None
    reference_url: str | None
    error: RunError | None
    model_id: str | None
    mode: RunMode
    created_at: UtcTimestamp
    started_at: UtcTimestamp | None
    finished_at: UtcTimestamp | None


class Event(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    run_id: UUID4
    seq: PositiveInt
    timestamp: UtcTimestamp
    status: RunStatus
    round: RoundNumber
    message: str
    version_id: UUID4 | None
    level: EventLevel


class Version(BaseModel):
    id: UUID4
    project_id: UUID4
    run_id: UUID4
    number: PositiveInt
    base_version_id: UUID4 | None
    status: VersionStatus
    summary: str
    created_at: UtcTimestamp
    round: RoundNumber
    preview_available: bool


class VersionList(BaseModel):
    items: list[Version]


class VersionFileEntry(BaseModel):
    path: str
    size: NonNegativeInt


class VersionFileList(BaseModel):
    files: list[VersionFileEntry]


class VersionFile(BaseModel):
    path: str
    content: str


class VersionBinaryFile(BaseModel):
    path: str
    content: None
    binary: Literal[True]


class FileChange(BaseModel):
    path: str
    unified_diff: str


class VersionDiff(BaseModel):
    base_version_id: UUID4 | None
    added: list[str]
    modified: list[str]
    deleted: list[str]
    changes: list[FileChange]


class Build(BaseModel):
    status: CheckStatus
    logs: str


class Check(BaseModel):
    id: UUID4
    requirement_id: str
    expected: str
    observed: str
    status: CheckStatus
    severity: Severity
    evidence_ids: list[UUID4]


class Artifact(BaseModel):
    id: UUID4
    kind: Literal["screenshot", "log"]
    path: str


class PageSpec(BaseModel):
    route: str
    purpose: str
    actions: list[str]


class VisualSpec(BaseModel):
    observed: list[str]
    decisions: list[str]


class Requirement(BaseModel):
    id: str
    description: str
    mandatory: bool


class DesignSpec(BaseModel):
    pages: list[PageSpec]
    components: list[str]
    data: dict[str, JsonValue]
    visual: VisualSpec
    behavior: list[str]
    assumptions: list[str]
    requirements: list[Requirement]
    file_plan: list[str]


class ExpectationChange(BaseModel):
    check_id: UUID4
    requirement_id: str
    original_expected: str
    new_expected: str
    reason: str


class Report(BaseModel):
    version_id: UUID4
    round: RoundNumber
    duration_ms: NonNegativeInt
    build: Build
    checks: list[Check]
    findings: list[str]
    artifacts: list[Artifact]
    design_spec: DesignSpec
    test_plan: TestPlan
    expectation_changes: list[ExpectationChange]
    model_id: str | None
    mode: RunMode
    fix_rounds: RoundNumber
