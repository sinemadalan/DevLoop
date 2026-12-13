from dataclasses import dataclass
from typing import Any, Protocol


@dataclass
class VersionSnapshot:
    id: str
    number: int
    files: dict[str, str]
    plan: dict | None


@dataclass
class RunContext:
    run_id: str
    project_id: str
    prompt: str
    image_path: str | None
    base_version: VersionSnapshot | None
    model_id: str | None


@dataclass
class VersionRef:
    id: str
    number: int


class Ports(Protocol):
    def emit(
        self, status: str, round: int, message: str, version_id: str | None = None
    ) -> None: ...

    def save_version(
        self, files: dict[str, str], plan: dict, summary: str, base_version_id: str | None
    ) -> VersionRef: ...

    def save_report(
        self, version_id: str, report: dict, artifacts: list[tuple[str, bytes, str]]
    ) -> None: ...

    def set_version_status(self, version_id: str, status: str) -> None: ...

    def is_cancelled(self) -> bool: ...

    def get_version(self, version_id: str) -> VersionSnapshot: ...


@dataclass
class RunOutcome:
    status: str
    latest_version_id: str | None
    last_successful_version_id: str | None
    error: dict | None


class Pipeline(Protocol):
    def run_pipeline(self, ctx: RunContext, ports: Ports, runner: Any) -> RunOutcome: ...
