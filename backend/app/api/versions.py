from fastapi import APIRouter
from fastapi.responses import RedirectResponse, Response

from ..schemas import (
    ErrorResponse, Report, VersionBinaryFile, VersionDiff, VersionFile, VersionFileList, VersionList,
)
from . import not_implemented


router = APIRouter(tags=["versions"], responses={501: {"model": ErrorResponse}})


@router.get("/projects/{id}/versions", response_model=VersionList)
def list_versions(id: str):
    not_implemented()


@router.get("/versions/{id}/files", response_model=VersionFileList | VersionFile | VersionBinaryFile)
def get_version_files(id: str, path: str | None = None):
    not_implemented()


@router.get("/versions/{id}/report", response_model=Report)
def get_version_report(id: str):
    not_implemented()


@router.get("/versions/{id}/preview", status_code=307, response_class=RedirectResponse)
def get_version_preview(id: str):
    not_implemented()


@router.get("/versions/{id}/export", response_class=Response)
def export_version(id: str):
    not_implemented()


@router.get("/versions/{id}/diff", response_model=VersionDiff)
def get_version_diff(id: str):
    not_implemented()


@router.get("/versions/{id}/artifacts/{artifact_id}", response_class=Response)
def get_version_artifact(id: str, artifact_id: str):
    not_implemented()
