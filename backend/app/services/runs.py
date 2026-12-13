from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import Settings
from ..models import Asset, Run, RunRequest, Version, new_id, utc_now
from ..schemas import TERMINAL_RUN_STATUSES, Run as RunResponse, RunAccepted, RunError
from .events import emit
from .images import PreparedImage
from .storage import ensure_directory


def _existing_run(session: Session, key: str, digest: str) -> RunAccepted | None:
    row = session.execute(
        select(Run.id, RunRequest.payload_hash)
        .join(RunRequest, Run.request_id == RunRequest.id)
        .where(RunRequest.idempotency_key == key)
    ).one_or_none()
    if row is None:
        return None
    if row.payload_hash != digest:
        raise HTTPException(
            409,
            {"code": "IDEMPOTENCY_CONFLICT", "message": "Idempotency key already used for a different payload."},
        )
    return RunAccepted(run_id=row.id, status="queued")


def persist_run(
    session: Session,
    settings: Settings,
    project_id: str,
    key: str,
    prompt: str,
    base_version_id: str | None,
    image: PreparedImage | None,
) -> RunAccepted:
    payload = [project_id, prompt, base_version_id, image.digest if image else None]
    digest = sha256(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    if existing := _existing_run(session, key, digest):
        return existing

    try:
        with ExitStack() as cleanup:
            asset_id = None
            if image is not None:
                asset_id = new_id()
                relative = Path("projects", project_id, "assets", f"{asset_id}.{image.extension}")
                directory = ensure_directory(settings.data_dir, relative.parent)
                for path, data in (
                    (directory / relative.name, image.original),
                    (directory / f"{asset_id}.analysis.png", image.analysis),
                ):
                    with path.open("xb") as file:
                        cleanup.callback(path.unlink, missing_ok=True)
                        file.write(data)
                session.add(Asset(
                    id=asset_id,
                    project_id=project_id,
                    mime=image.mime,
                    relative_path=relative.as_posix(),
                    size=len(image.original),
                ))
                session.flush()

            now = utc_now()
            run_request = RunRequest(
                project_id=project_id, prompt=prompt, base_version_id=base_version_id,
                asset_id=asset_id, idempotency_key=key, payload_hash=digest, created_at=now,
            )
            session.add(run_request)
            session.flush()
            run = Run(
                request_id=run_request.id, project_id=project_id, status="queued", round=0,
                mode={"fake": "mock", "fixture": "recorded", "real": "real"}[settings.pipeline_mode],
                model_id=None if settings.pipeline_mode == "fixture" else settings.model_id,
                created_at=now,
            )
            session.add(run)
            session.flush()
            emit(session, run.id, "queued", 0, "queued")
            session.commit()
            cleanup.pop_all()
            return RunAccepted(run_id=run.id, status="queued")
    except IntegrityError:
        session.rollback()
        if existing := _existing_run(session, key, digest):
            return existing
        raise


def version_ids(session: Session, run_id: str) -> tuple[str | None, str | None]:
    query = select(Version.id).where(Version.run_id == run_id).order_by(Version.number.desc()).limit(1)
    latest = session.scalar(query)
    successful = session.scalar(query.where(Version.status == "passed"))
    return latest, successful


def run_response(session: Session, run: Run) -> RunResponse:
    request_record = session.get(RunRequest, run.request_id)
    latest, successful = run.latest_version_id, run.last_successful_version_id
    if run.status not in TERMINAL_RUN_STATUSES:
        latest, successful = version_ids(session, run.id)
    return RunResponse(
        id=run.id,
        project_id=run.project_id,
        status=run.status,
        round=run.round,
        latest_version_id=latest,
        last_successful_version_id=successful,
        reference_url=f"/runs/{run.id}/reference" if request_record.asset_id else None,
        error=RunError(code=run.error_code, message=run.error_message) if run.error_code else None,
        model_id=run.model_id,
        mode=run.mode,
        created_at=run.created_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
    )


def reference_path(session: Session, settings: Settings, run: Run) -> Path | None:
    request_record = session.get(RunRequest, run.request_id)
    if request_record.asset_id is None:
        return None
    asset = session.get(Asset, request_record.asset_id)
    if asset is None:
        return None
    return settings.data_dir / Path(asset.relative_path).with_suffix(".analysis.png")
