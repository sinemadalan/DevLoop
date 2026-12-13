import asyncio
import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session
from sse_starlette import EventSourceResponse
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException

from ..db import DatabaseSession, begin_immediate
from ..models import Event, Project, Run, Version, utc_now
from ..schemas import (
    TERMINAL_RUN_STATUSES,
    ErrorResponse,
    Event as ProgressEvent,
    Run as RunResponse,
    RunAccepted,
)
from ..services.events import emit
from ..services.images import RunMultipartParser, prepare_image
from ..services.runs import persist_run, reference_path, run_response


router = APIRouter(tags=["runs"], responses={404: {"model": ErrorResponse}})


def _get_run(session: Session, run_id: str) -> Run:
    run = session.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "Run not found.")
    return run


@router.post(
    "/projects/{id}/runs",
    status_code=202,
    responses={code: {"model": ErrorResponse} for code in (409, 413, 415, 422)},
    openapi_extra={
        "parameters": [{"name": "Idempotency-Key", "in": "header", "required": True,
                        "schema": {"type": "string", "minLength": 1}}],
        "requestBody": {
            "required": True,
            "content": {"multipart/form-data": {"schema": {
                "type": "object",
                "required": ["prompt"],
                "properties": {
                    "prompt": {"type": "string", "minLength": 1, "maxLength": 8000},
                    "base_version_id": {"type": "string", "format": "uuid"},
                    "image": {"type": "string", "format": "binary"},
                },
            }}},
        },
    },
)
async def create_run(id: str, request: Request, session: DatabaseSession) -> RunAccepted:
    if await run_in_threadpool(session.get, Project, id) is None:
        raise HTTPException(404, "Project not found.")
    key = request.headers.get("Idempotency-Key", "").strip()
    if not key:
        raise HTTPException(422, "Idempotency-Key is required.")
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "multipart/form-data":
        raise HTTPException(422, "Expected multipart/form-data.")

    try:
        form = await RunMultipartParser(
            request.headers, request.stream(), max_files=1, max_fields=4, max_part_size=128 * 1024
        ).parse()
    except MultiPartException as exc:
        raise HTTPException(422, "Invalid multipart data.") from exc

    try:
        prompt = form.get("prompt")
        if not isinstance(prompt, str) or len(form.getlist("prompt")) != 1 or not 1 <= len(prompt.strip()) <= 8000:
            raise HTTPException(422, "prompt must contain 1 to 8000 characters after trimming.")

        base_id = form.get("base_version_id")
        if base_id is not None:
            if not isinstance(base_id, str) or not base_id.strip() or len(form.getlist("base_version_id")) != 1:
                raise HTTPException(422, "base_version_id must be a version ID.")
            base_id = base_id.strip()
            base_version = await run_in_threadpool(session.get, Version, base_id)
            if base_version is None:
                raise HTTPException(404, "Base version not found.")
            if base_version.project_id != id:
                raise HTTPException(
                    409, {"code": "BASE_VERSION_CONFLICT", "message": "Base version belongs to another project."}
                )

        upload = form.get("image")
        image = None
        if upload is not None:
            if not isinstance(upload, UploadFile) or len(form.getlist("image")) != 1:
                raise HTTPException(415, "Image must be a decodable PNG, JPEG, or WebP.")
            image = await run_in_threadpool(prepare_image, upload)

        return await run_in_threadpool(
            persist_run, session, request.app.state.settings, id, key, prompt.strip(), base_id, image
        )
    finally:
        await form.close()


@router.get("/runs/{id}")
def get_run(id: str, session: DatabaseSession) -> RunResponse:
    return run_response(session, _get_run(session, id))


@router.get("/runs/{id}/reference", response_class=FileResponse)
def get_reference(id: str, request: Request, session: DatabaseSession) -> FileResponse:
    run = _get_run(session, id)
    path = reference_path(session, request.app.state.settings, run)
    if path is None or not path.is_file():
        raise HTTPException(404, {"message": "Reference image not found.", "run_id": id})
    return FileResponse(path, media_type="image/png")


@router.post("/runs/{id}/cancel", status_code=202)
def cancel_run(id: str, session: DatabaseSession) -> RunResponse:
    begin_immediate(session)
    run = _get_run(session, id)
    if run.status == "queued":
        run.cancel_requested = True
        run.finished_at = utc_now()
        emit(session, id, "cancelled", run.round, "cancelled")
    elif run.status not in TERMINAL_RUN_STATUSES and not run.cancel_requested:
        run.cancel_requested = True
        emit(session, id, run.status, run.round, "cancel requested")
    response = run_response(session, run)
    session.commit()
    return response


def _read_progress(session_factory, run_id: str, after: int) -> tuple[bool, list[ProgressEvent]]:
    with session_factory() as session:
        status = session.scalar(select(Run.status).where(Run.id == run_id))
        query = select(Event).where(Event.run_id == run_id, Event.seq > after).order_by(Event.seq)
        events = [ProgressEvent.model_validate(event) for event in session.scalars(query)]
        return status is None or status in TERMINAL_RUN_STATUSES, events


@router.get("/runs/{id}/events", response_class=EventSourceResponse, responses={422: {"model": ErrorResponse}})
async def stream_events(id: str, request: Request, after_seq: str | None = None) -> EventSourceResponse:
    session_factory = request.app.state.session_factory

    def check_run() -> None:
        with session_factory() as session:
            _get_run(session, id)

    await run_in_threadpool(check_run)
    cursor = request.headers.get("Last-Event-ID", after_seq if after_seq is not None else "0")
    if not re.fullmatch(r"[0-9]+", cursor):
        raise HTTPException(422, {"message": "Event cursor must be a non-negative integer.", "run_id": id})

    # SQLite event IDs fit in a signed 64-bit integer. A larger cursor is
    # already ahead of every possible event.
    cursor = cursor.lstrip("0") or "0"
    last = min(int(cursor[:19]), 2**63 - 1) if len(cursor) <= 19 else 2**63 - 1

    async def progress():
        nonlocal last
        while not await request.is_disconnected():
            terminal, events = await run_in_threadpool(_read_progress, session_factory, id, last)
            for event in events:
                last = event.seq
                yield {"id": str(event.seq), "event": "progress", "data": event.model_dump_json()}
            if terminal:
                return
            await asyncio.sleep(0.5)

    return EventSourceResponse(progress(), ping=15, sep="\n")
