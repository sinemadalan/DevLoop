from fastapi import APIRouter
from sqlalchemy import select

from ..db import DatabaseSession
from ..models import Project as ProjectRecord
from ..models import Run, Version, utc_now
from ..schemas import ErrorResponse, Project, ProjectCreate, ProjectList


router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("", status_code=201, responses={422: {"model": ErrorResponse}})
def create_project(body: ProjectCreate, session: DatabaseSession) -> Project:
    now = utc_now()
    project = ProjectRecord(name=body.name, created_at=now, updated_at=now)
    session.add(project)
    session.commit()
    return Project.model_validate(project)


@router.get("")
def list_projects(session: DatabaseSession) -> ProjectList:
    latest_run = (
        select(Run.status).where(Run.project_id == ProjectRecord.id)
        .order_by(Run.created_at.desc(), Run.id.desc()).limit(1).scalar_subquery()
    )
    latest_viewable = (
        select(Version.id).where(Version.project_id == ProjectRecord.id, Version.status == "passed")
        .order_by(Version.number.desc()).limit(1).scalar_subquery()
    )
    query = select(ProjectRecord, latest_run, latest_viewable).order_by(
        ProjectRecord.updated_at.desc(), ProjectRecord.id
    )
    return ProjectList(items=[
        Project(
            id=project.id, name=project.name, created_at=project.created_at, updated_at=project.updated_at,
            latest_run_status=status, latest_viewable_version_id=version_id,
        )
        for project, status, version_id in session.execute(query)
    ])
