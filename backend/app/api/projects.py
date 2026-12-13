from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_session
from ..models import Project as ProjectRecord
from ..models import utc_now
from ..schemas import ErrorResponse, Project, ProjectCreate, ProjectList


router = APIRouter(prefix="/projects", tags=["projects"])
DatabaseSession = Annotated[Session, Depends(get_session)]


@router.post("", status_code=201, responses={422: {"model": ErrorResponse}})
def create_project(body: ProjectCreate, session: DatabaseSession) -> Project:
    now = utc_now()
    project = ProjectRecord(name=body.name, created_at=now, updated_at=now)
    session.add(project)
    session.commit()
    return Project.model_validate(project)


@router.get("")
def list_projects(session: DatabaseSession) -> ProjectList:
    query = select(ProjectRecord).order_by(ProjectRecord.updated_at.desc(), ProjectRecord.id)
    return ProjectList(items=[Project.model_validate(project) for project in session.scalars(query)])
