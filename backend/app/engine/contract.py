from dataclasses import dataclass
from typing import Literal, Protocol


EventLevel = Literal["info", "warn", "error"]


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


@dataclass
class SandboxResult:
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool


class Sandbox(Protocol):
    def run(
        self, workdir: str, cmd: list[str], timeout_sec: int, env: dict | None = None
    ) -> SandboxResult:
        """Mount workdir at /work and run cmd inside the container."""
        ...

    def available(self) -> bool: ...

    def isolation_info(self) -> dict: ...


class Ports(Protocol):
    def emit(
        self,
        status: str,
        round: int,
        message: str,
        version_id: str | None = None,
        level: EventLevel = "info",
    ) -> None: ...

    def save_version(
        self,
        files: dict[str, str],
        plan: dict,
        summary: str,
        base_version_id: str | None,
        round: int,
        meta: dict | None = None,
    ) -> VersionRef: ...

    def save_build(self, version_id: str, dist_dir: str) -> None: ...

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
    def run_pipeline(self, ctx: RunContext, ports: Ports, runner: Sandbox) -> RunOutcome: ...
