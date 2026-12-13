from sqlite3 import SQLITE_CONSTRAINT_UNIQUE

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..engine.contract import EventLevel
from ..models import Event, Project, Run, utc_now
from ..schemas import TERMINAL_RUN_STATUSES, RunStatus


def emit(
    session: Session,
    run_id: str,
    status: str,
    round: int,
    message: str,
    version_id: str | None = None,
    level: EventLevel = "info",
) -> Event | None:
    """Append progress and update the run in the caller's transaction."""
    status = RunStatus(status)
    if not 0 <= round <= 3:
        raise ValueError("Round must be between 0 and 3.")
    if level not in ("info", "warn", "error"):
        raise ValueError("Invalid event level.")

    # Acquire the write lock before reading the current sequence. SQLite holds
    # it until the surrounding transaction commits.
    project_id = session.scalar(
        update(Run)
        .where(Run.id == run_id, Run.status.not_in(TERMINAL_RUN_STATUSES))
        .values(status=status, round=round)
        .returning(Run.project_id)
    )
    if project_id is None:
        return None

    for attempt in range(4):
        try:
            with session.begin_nested():
                previous = session.scalar(
                    select(Event).where(Event.run_id == run_id).order_by(Event.seq.desc()).limit(1)
                )
                if previous is not None and (previous.status, previous.round, previous.message) == (
                    status, round, message,
                ):
                    return None
                seq = previous.seq + 1 if previous is not None else 1
                timestamp = utc_now()
                event = Event(
                    run_id=run_id,
                    seq=seq,
                    timestamp=timestamp,
                    status=status,
                    round=round,
                    message=message,
                    version_id=version_id,
                    level=level,
                )
                session.add(event)
                session.flush()
            break
        except IntegrityError as exc:
            if attempt == 3 or getattr(exc.orig, "sqlite_errorcode", None) != SQLITE_CONSTRAINT_UNIQUE:
                raise

    session.execute(update(Project).where(Project.id == project_id).values(updated_at=timestamp))
    return event
