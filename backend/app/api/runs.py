from fastapi import APIRouter
from sse_starlette import EventSourceResponse

from ..schemas import ErrorResponse, Run, RunAccepted
from . import not_implemented


router = APIRouter(tags=["runs"], responses={501: {"model": ErrorResponse}})


@router.post("/projects/{id}/runs", status_code=202, response_model=RunAccepted)
def create_run(id: str):
    not_implemented()


@router.get("/runs/{id}", response_model=Run)
def get_run(id: str):
    not_implemented()


@router.post("/runs/{id}/cancel", status_code=202, response_model=Run)
def cancel_run(id: str):
    not_implemented()


@router.get("/runs/{id}/events", response_class=EventSourceResponse)
def stream_events(id: str, after_seq: str | None = None):
    not_implemented()
