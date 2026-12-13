from io import BytesIO
from json import dumps
from pathlib import Path
import re
import unicodedata
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import DatabaseSession
from ..models import Artifact, Project, Report as SavedReport, Run, Version as SavedVersion
from ..schemas import (
    ErrorResponse, FileChange, Report, Version, VersionBinaryFile, VersionDiff,
    VersionFile, VersionFileEntry, VersionFileList, VersionList, VersionStatus, as_utc,
)
from ..services.diffs import patch_text
from ..services.storage import decode_source, preview_directory, source_directory, source_files, stored_path


router = APIRouter(tags=["versions"], responses={404: {"model": ErrorResponse}})


def _version(session: Session, id: str) -> SavedVersion:
    version = session.get(SavedVersion, id)
    if version is None:
        raise HTTPException(404, "Version not found.")
    return version


def _source(request: Request, version: SavedVersion) -> Path:
    directory = source_directory(request.app.state.settings.data_dir, version.source_dir)
    if directory is None:
        raise HTTPException(404, "Version source not found.")
    return directory


@router.get("/projects/{id}/versions")
def list_versions(id: str, request: Request, session: DatabaseSession) -> VersionList:
    if session.get(Project, id) is None:
        raise HTTPException(404, "Project not found.")
    data_dir = request.app.state.settings.data_dir
    query = select(SavedVersion).where(SavedVersion.project_id == id).order_by(SavedVersion.number.desc())
    return VersionList(items=[
        Version(
            id=v.id, project_id=v.project_id, run_id=v.run_id, number=v.number, round=v.round,
            base_version_id=v.base_version_id, status=v.status, summary=v.summary,
            created_at=v.created_at, preview_available=preview_directory(data_dir, v.id) is not None,
        )
        for v in session.scalars(query)
    ])


@router.get("/versions/{id}/files")
def get_version_files(
    id: str, request: Request, session: DatabaseSession, path: str | None = None
) -> VersionFileList | VersionFile | VersionBinaryFile:
    source = _source(request, _version(session, id))
    if path is None:
        return VersionFileList(files=[
            VersionFileEntry(path=name, size=file.stat().st_size) for name, file in sorted(source_files(source))
        ])
    file = stored_path(source, path)
    if file is None or not file.is_file():
        raise HTTPException(404, "Version file not found.")
    name = file.relative_to(source).as_posix()
    content = decode_source(file.read_bytes())
    if content is None:
        return VersionBinaryFile(path=name, content=None, binary=True)
    return VersionFile(path=name, content=content)


@router.get("/versions/{id}/report")
def get_version_report(id: str, session: DatabaseSession) -> Report:
    version = _version(session, id)
    saved = session.get(SavedReport, id)
    if saved is None:
        raise HTTPException(404, "Version report not found.")
    report = saved.report_json
    if version.plan_json is not None:
        report = report | {"design_spec": version.plan_json}
    return Report.model_validate(report)


@router.get("/versions/{id}/preview", status_code=307, response_class=RedirectResponse,
            responses={409: {"model": ErrorResponse}})
def get_version_preview(id: str, request: Request, session: DatabaseSession) -> RedirectResponse:
    version = _version(session, id)
    settings = request.app.state.settings
    if preview_directory(settings.data_dir, version.id) is None:
        raise HTTPException(409, {"code": "PREVIEW_NOT_READY", "message": "Version preview is not ready."})
    return RedirectResponse(f"{settings.preview_origin.rstrip('/')}/v/{version.id}/", status_code=307)


def _excluded_export_name(name: str) -> bool:
    name = name.casefold()
    return name in {"node_modules", "dist"} or name.startswith(".env") or name.endswith((".pem", ".key"))


def _project_slug(name: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", name.casefold().replace("ı", "i")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name).strip("-") or "project"


@router.get("/versions/{id}/export", response_class=Response,
            responses={200: {"content": {"application/zip": {}}}})
def export_version(id: str, request: Request, session: DatabaseSession) -> Response:
    version = _version(session, id)
    source = _source(request, version)
    run = session.get(Run, version.run_id)
    project = session.get(Project, version.project_id)
    status = VersionStatus(version.status)
    metadata = {
        "project_id": version.project_id,
        "version_id": version.id,
        "number": version.number,
        "round": version.round,
        "status": status,
        "base_version_id": version.base_version_id,
        "created_at": as_utc(version.created_at).isoformat().replace("+00:00", "Z"),
        "model_id": run.model_id,
        "mode": run.mode,
    }
    payload = BytesIO()
    with ZipFile(payload, "w", compression=ZIP_DEFLATED) as archive:
        for name, file in source_files(source, _excluded_export_name):
            if name.split("/")[0] != "DEVLOOP_VERSION.json":
                archive.write(file, name)
        if "README.md" not in archive.namelist():
            archive.writestr("README.md", "# DevLoop\n\nBuild the project with `npm ci && npm run build`.\n")
        archive.writestr("DEVLOOP_VERSION.json", dumps(metadata, indent=2) + "\n")
    filename = f"devloop-{_project_slug(project.name)}-v{version.number}-{status}.zip"
    return Response(payload.getvalue(), media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{filename}"',
    })


@router.get("/versions/{id}/diff")
def get_version_diff(id: str, request: Request, session: DatabaseSession) -> VersionDiff:
    version = _version(session, id)
    if version.diff_json is not None:
        return VersionDiff.model_validate(version.diff_json)
    if version.base_version_id is not None:
        raise HTTPException(404, "Version diff not found.")

    changes = []
    for name, file in sorted(source_files(_source(request, version))):
        content = decode_source(file.read_bytes())
        patch = (
            f"Binary files /dev/null and b/{name} differ\n" if content is None
            else patch_text("", content, "/dev/null", f"b/{name}") or f"--- /dev/null\n+++ b/{name}\n"
        )
        changes.append(FileChange(path=name, unified_diff=patch))
    return VersionDiff(base_version_id=None, added=[change.path for change in changes],
                       modified=[], deleted=[], changes=changes)


@router.get("/versions/{id}/artifacts/{artifact_id}", response_class=FileResponse)
def get_version_artifact(id: str, artifact_id: str, request: Request, session: DatabaseSession) -> FileResponse:
    version = _version(session, id)
    artifact = session.scalar(select(Artifact).where(Artifact.id == artifact_id, Artifact.version_id == version.id))
    if artifact is None or not artifact.path.startswith("artifacts/"):
        raise HTTPException(404, "Version artifact not found.")
    file = stored_path(request.app.state.settings.data_dir, f"versions/{version.id}/{artifact.path}")
    media_types = {"screenshot": "image/png", "log": "text/plain; charset=utf-8"}
    if file is None or not file.is_file() or artifact.kind not in media_types:
        raise HTTPException(404, "Version artifact not found.")
    return FileResponse(
        file, media_type=media_types[artifact.kind], filename=file.name, content_disposition_type="inline",
        headers={"X-Content-Type-Options": "nosniff"},
    )
