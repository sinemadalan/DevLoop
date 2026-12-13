from contextlib import ExitStack
from pathlib import Path
from shutil import copytree, rmtree
from tempfile import TemporaryDirectory
from uuid import UUID

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from .db import begin_immediate
from .engine.contract import EventLevel, VersionRef, VersionSnapshot
from .models import Artifact, Report, Run, TestResult, Version, new_id
from .schemas import TERMINAL_RUN_STATUSES, Report as ReportPayload, VersionStatus
from .services.diffs import patch_text
from .services.events import emit
from .services.storage import ensure_directory, normalize_path


SOURCE_EXTENSIONS = {".ts", ".tsx", ".js", ".jsx", ".css", ".json", ".html", ".md", ".svg", ".png", ".txt"}
MAX_FILES = 200
MAX_FILE_SIZE = 512 * 1024
MAX_SOURCE_SIZE = 5 * 1024 * 1024
MAX_BUILD_SIZE = 50 * 1024 * 1024
TerminalEvent = tuple[str, int, str, str | None, EventLevel]


def _source_files(files: dict[str, str]) -> dict[Path, bytes]:
    if len(files) > MAX_FILES:
        raise ValueError("At most 200 source files are allowed.")

    result = {}
    total_size = 0
    for name, content in files.items():
        parts = name.split("/")
        if any(part in ("", ".", "..") for part in parts) or any(c in name for c in "\\:\x00"):
            raise ValueError(f"Invalid source path: {name!r}.")
        path = Path(*parts)
        if path.suffix.lower() not in SOURCE_EXTENSIONS:
            raise ValueError(f"Invalid source extension: {name!r}.")
        data = content.encode("utf-8")
        total_size += len(data)
        if len(data) > MAX_FILE_SIZE or total_size > MAX_SOURCE_SIZE:
            raise ValueError("Source size exceeds the allowed limit.")
        result[path] = data

    for path in result:
        if any(parent in result for parent in path.parents):
            raise ValueError(f"Source path overlaps a file: {path.as_posix()!r}.")
    return result


def _diff(base: VersionSnapshot, files: dict[str, str]) -> dict:
    before = base.files
    added = sorted(files.keys() - before.keys())
    deleted = sorted(before.keys() - files.keys())
    modified = sorted(path for path in files.keys() & before.keys() if files[path] != before[path])
    changes = []
    for path in sorted(added + deleted + modified):
        patch = patch_text(
            before.get(path, ""), files.get(path, ""),
            f"a/{path}" if path in before else "/dev/null",
            f"b/{path}" if path in files else "/dev/null",
        )
        changes.append({"path": path, "unified_diff": patch})
    return {"base_version_id": base.id, "added": added, "modified": modified, "deleted": deleted, "changes": changes}


def _validate_build(directory: Path) -> None:
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Build output must be a directory.")
    total = 0
    for entry in directory.rglob("*"):
        name = entry.relative_to(directory).as_posix()
        if normalize_path(name) != name or entry.is_symlink() or not (entry.is_dir() or entry.is_file()):
            raise ValueError("Build output must contain regular files and directories.")
        if entry.is_file():
            total += entry.stat().st_size
            if total > MAX_BUILD_SIZE:
                raise ValueError("Build output must be at most 50 MB.")
    if not (directory / "index.html").is_file():
        raise ValueError("Build output must contain index.html.")


def _remove_source_tree(path: Path) -> None:
    if not path.exists():
        return
    for directory in path.rglob("*"):
        if directory.is_dir() and not directory.is_symlink():
            directory.chmod(0o700)
    path.chmod(0o700)
    rmtree(path)


def cleanup_run_workspace(session: Session, data_dir: Path, run_id: str) -> None:
    workspace = data_dir / "tmp" / run_id
    if workspace.parent.is_symlink() or workspace.is_symlink() or not workspace.is_dir():
        return
    versions = data_dir / "versions"
    for item in workspace.iterdir():
        if item.is_symlink() or not item.is_dir():
            continue
        # A version staging entry retains its ID until publication commits.
        try:
            identifier = UUID(item.name)
        except ValueError:
            continue
        if identifier.version != 4 or str(identifier) != item.name:
            continue
        dest = versions / item.name
        if (
            not versions.is_symlink()
            and not dest.is_symlink()
            and dest.is_dir()
            and session.get(Version, item.name) is None
        ):
            _remove_source_tree(dest)
    _remove_source_tree(workspace)


class DbPorts:
    def __init__(self, session_factory: sessionmaker[Session], data_dir: Path, run_id: str, project_id: str):
        self.session_factory = session_factory
        self.data_dir = data_dir
        self.run_id = run_id
        self.project_id = project_id
        self.terminal_event: TerminalEvent | None = None

    def emit(
        self, status: str, round: int, message: str, version_id: str | None = None,
        level: EventLevel = "info",
    ) -> None:
        if status in TERMINAL_RUN_STATUSES:
            # Publishing the terminal event is deferred until the outcome can
            # be persisted in the same transaction.
            if self.terminal_event is None:
                self.terminal_event = (status, round, message, version_id, level)
            return
        with self.session_factory.begin() as session:
            emit(session, self.run_id, status, round, message, version_id, level)

    def is_cancelled(self) -> bool:
        with self.session_factory() as session:
            run = session.get(Run, self.run_id)
            return run is None or run.cancel_requested or run.status in TERMINAL_RUN_STATUSES

    def _version(self, session: Session, version_id: str, *, own_run: bool = False) -> Version:
        version = session.get(Version, version_id)
        if version is None or version.project_id != self.project_id or (own_run and version.run_id != self.run_id):
            raise ValueError("Version is outside the current run or project.")
        return version

    def save_version(
        self, files: dict[str, str], plan: dict, summary: str, base_version_id: str | None,
        round: int, meta: dict | None = None,
    ) -> VersionRef:
        if not 0 <= round <= 3:
            raise ValueError("Round must be between 0 and 3.")
        sources = _source_files(files)
        diff = _diff(self.get_version(base_version_id), files) if base_version_id is not None else None
        version_id = new_id()
        workspace = ensure_directory(self.data_dir, Path("tmp", self.run_id))
        staging = workspace / version_id
        staging.mkdir()
        try:
            staged_source = staging / "src"
            staged_source.mkdir()
            for path, data in sources.items():
                file = staged_source / path
                file.parent.mkdir(parents=True, exist_ok=True)
                with file.open("xb") as stream:
                    stream.write(data)
                file.chmod(0o444)
            with ExitStack() as rollback:
                with self.session_factory.begin() as session:
                    begin_immediate(session)
                    number = session.scalar(
                        select(func.coalesce(func.max(Version.number), 0) + 1)
                        .where(Version.project_id == self.project_id)
                    )
                    relative_source = Path("versions", version_id, "src")
                    session.add(Version(
                        id=version_id, run_id=self.run_id, project_id=self.project_id,
                        number=number, round=round, base_version_id=base_version_id, summary=summary,
                        source_dir=relative_source.as_posix(), status="created", plan_json=plan,
                        meta_json=meta, diff_json=diff,
                    ))
                    session.flush()
                    versions = ensure_directory(self.data_dir, Path("versions"))
                    destination = versions / version_id
                    destination.mkdir()
                    rollback.callback(_remove_source_tree, destination)
                    source = destination / "src"
                    staged_source.rename(source)
                    for directory in source.rglob("*"):
                        if directory.is_dir():
                            directory.chmod(0o555)
                    source.chmod(0o555)
                rollback.pop_all()
            return VersionRef(version_id, number)
        finally:
            _remove_source_tree(staging)

    def save_build(self, version_id: str, dist_dir: str) -> None:
        source = Path(dist_dir)
        if ".." in source.parts:
            raise ValueError("Build output path may not contain '..'.")
        _validate_build(source)
        workspace = ensure_directory(self.data_dir, Path("tmp", self.run_id))
        with TemporaryDirectory(dir=workspace) as staging, ExitStack() as rollback:
            staged = Path(staging) / "dist"
            copytree(source, staged, symlinks=True)
            _validate_build(staged)
            with self.session_factory.begin() as session:
                begin_immediate(session)
                self._version(session, version_id, own_run=True)
                version_dir = ensure_directory(self.data_dir, Path("versions", version_id))
                destination = version_dir / "dist"
                if destination.is_symlink():
                    raise ValueError("Build destination must not use symlinks.")
                if destination.exists():
                    _validate_build(destination)
                else:
                    staged.rename(destination)
                    rollback.callback(_remove_source_tree, destination)
                for entry in destination.rglob("*"):
                    entry.chmod(0o555 if entry.is_dir() else 0o444)
                destination.chmod(0o555)
            rollback.pop_all()

    def get_version(self, version_id: str) -> VersionSnapshot:
        with self.session_factory() as session:
            version = self._version(session, version_id)
            source = self.data_dir / version.source_dir
            if not source.is_dir() or not source.resolve().is_relative_to(self.data_dir.resolve()):
                raise ValueError("Invalid version source directory.")
            if source.is_symlink() or source.parent.is_symlink() or (self.data_dir / "versions").is_symlink():
                raise ValueError("Version source must not use symlinks.")
            files = {}
            for path in sorted(source.rglob("*")):
                if path.is_symlink():
                    raise ValueError("Version source must not use symlinks.")
                if path.is_file():
                    files[path.relative_to(source).as_posix()] = path.read_bytes().decode("utf-8")
            return VersionSnapshot(version.id, version.number, files, version.plan_json)

    def set_version_status(self, version_id: str, status: str) -> None:
        with self.session_factory.begin() as session:
            self._version(session, version_id, own_run=True).status = VersionStatus(status)

    def save_report(self, version_id: str, report: dict, artifacts: list[tuple[str, bytes, str]]) -> None:
        parsed = ReportPayload.model_validate(report)
        if str(parsed.version_id) != version_id:
            raise ValueError("Report version does not match.")

        supplied = {}
        for filename, data, kind in artifacts:
            if not filename or any(c in filename for c in "/\\:\x00") or filename in (".", "..") or filename in supplied:
                raise ValueError("Invalid or duplicate artifact filename.")
            supplied[filename] = data, kind

        workspace = ensure_directory(self.data_dir, Path("tmp", self.run_id))
        with TemporaryDirectory(dir=workspace) as staging, ExitStack() as rollback:
            with self.session_factory.begin() as session:
                begin_immediate(session)
                self._version(session, version_id, own_run=True)
                if supplied:
                    ensure_directory(self.data_dir, Path("versions", version_id, "artifacts"))
                session.execute(delete(TestResult).where(TestResult.version_id == version_id))
                session.execute(delete(Artifact).where(Artifact.version_id == version_id))
                declared = set()
                for artifact in parsed.artifacts:
                    filename = Path(artifact.path).name
                    pair = supplied.pop(filename, None)
                    if pair is None or pair[1] != artifact.kind or artifact.id in declared:
                        raise ValueError("Report artifact does not match the supplied files.")
                    declared.add(artifact.id)
                    extension = "png" if artifact.kind == "screenshot" else "txt"
                    relative = Path("artifacts", f"{artifact.id}.{extension}")
                    target = self.data_dir / "versions" / version_id / relative
                    if target.exists() or target.is_symlink():
                        if target.is_symlink() or target.read_bytes() != pair[0]:
                            raise ValueError("Artifact content conflicts with an existing ID.")
                    else:
                        staged = Path(staging) / target.name
                        staged.write_bytes(pair[0])
                        staged.rename(target)
                        rollback.callback(target.unlink, missing_ok=True)
                    artifact.path = relative.as_posix()
                    session.add(Artifact(id=str(artifact.id), version_id=version_id, kind=artifact.kind, path=artifact.path))

                if supplied:
                    raise ValueError("Artifact files must be declared in the report.")
                for check in parsed.checks:
                    if not set(check.evidence_ids).issubset(declared):
                        raise ValueError("Check evidence must refer to report artifacts.")
                    session.add(TestResult(
                        id=str(check.id), version_id=version_id, requirement_id=check.requirement_id,
                        expected=check.expected, observed=check.observed, status=check.status,
                        severity=check.severity, evidence_ids_json=[str(id_) for id_ in check.evidence_ids],
                    ))
                session.merge(Report(version_id=version_id, report_json=parsed.model_dump(mode="json")))
            rollback.pop_all()
