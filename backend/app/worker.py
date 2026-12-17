import logging
import multiprocessing
import os
import signal
from time import monotonic, sleep

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from .config import Settings
from .db import begin_immediate, build_engine, init_db
from .engine.contract import EventLevel, RunContext, RunOutcome, Sandbox
from .engine.fake_pipeline import FakePipeline
from .engine.fixture_pipeline import FixturePipeline
from .engine.sandbox import UnavailableSandbox
from .models import Event, Run, RunRequest, Version, utc_now
from .ports import DbPorts, TerminalEvent, cleanup_run_workspace
from .sandbox import DockerSandbox
from .schemas import TERMINAL_RUN_STATUSES, RunError
from .services.events import emit
from .services.runs import reference_path, version_ids


logger = logging.getLogger(__name__)
ACTIVE_STATUSES = ("planning", "coding", "testing", "correcting")
POLL_SECONDS = 1
CANCEL_GRACE_SECONDS = 5
PLANNING_EVENT_DELAY_SECONDS = 5
# The worker probes fresh at run start; the pipeline's own check within the
# same run reuses that result instead of probing (and possibly waiting) again.
RUN_SANDBOX_TTL_SEC = 60


def _with_isolation_reason(message: str, info: dict) -> str:
    reason, detail = info.get("reason"), info.get("reason_detail")
    suffix = f"[{reason}] {detail}" if reason and detail else reason
    if not isinstance(suffix, str) or not suffix or suffix in message:
        return message
    return f"{message} {suffix}"


def claim_next(session_factory: sessionmaker[Session]) -> str | None:
    with session_factory.begin() as session:
        begin_immediate(session)
        candidate = (
            select(Run.id).where(Run.status == "queued")
            .order_by(Run.created_at, Run.id).limit(1).scalar_subquery()
        )
        return session.scalar(
            update(Run).where(Run.id == candidate, Run.status == "queued")
            .values(status="planning", started_at=utc_now())
            .returning(Run.id)
        )


def _emit_planning_if_silent(session_factory: sessionmaker[Session], run_id: str) -> None:
    with session_factory.begin() as session:
        begin_immediate(session)
        run = session.get(Run, run_id)
        if run is not None and run.status == "planning" and not session.scalar(
            select(Event.id).where(Event.run_id == run_id, Event.seq > 1).limit(1)
        ):
            emit(session, run_id, "planning", run.round, "planning")


def _finish(
    session: Session,
    run: Run,
    status: str,
    message: str,
    *,
    outcome: RunOutcome | None = None,
    terminal_event: TerminalEvent | None = None,
    error: RunError | None = None,
) -> None:
    if run.status in TERMINAL_RUN_STATUSES:
        return
    if status not in TERMINAL_RUN_STATUSES:
        raise ValueError("Run outcome must be terminal.")

    round_number = run.round
    if outcome is not None and run.cancel_requested:
        status, message, error = "cancelled", "cancelled", None
    if outcome is not None:
        latest, successful = outcome.latest_version_id, outcome.last_successful_version_id
        for version_id, must_have_passed in ((latest, False), (successful, True)):
            if version_id is not None:
                version = session.get(Version, version_id)
                if version is None or version.run_id != run.id or (must_have_passed and version.status != "passed"):
                    raise ValueError("Run outcome refers to an invalid version.")
    else:
        # The pipeline did not finish these versions; leave none of them looking active.
        session.execute(
            update(Version)
            .where(Version.run_id == run.id, Version.status.in_(("created", "testing")))
            .values(status="not_run")
        )
        latest, successful = version_ids(session, run.id)

    version_id = latest
    level: EventLevel = "error" if error is not None else "info"
    if terminal_event is not None and terminal_event[0] == status:
        _, round_number, message, event_version, level = terminal_event
        if event_version is not None:
            version = session.get(Version, event_version)
            if version is None or version.run_id != run.id:
                raise ValueError("Terminal event refers to an invalid version.")
            version_id = event_version

    run.latest_version_id = latest
    run.last_successful_version_id = successful
    run.error_code = error.code if error is not None else None
    run.error_message = error.message if error is not None else None
    run.finished_at = utc_now()
    emit(session, run.id, status, round_number, message, version_id, level)


def _finish_worker_error(
    session_factory: sessionmaker[Session],
    run_id: str,
    status: str,
    message: str,
    error: RunError | None = None,
) -> None:
    with session_factory.begin() as session:
        begin_immediate(session)
        run = session.get(Run, run_id)
        if run is not None:
            _finish(session, run, status, message, error=error)


def recover_interrupted(session_factory: sessionmaker[Session], settings: Settings) -> int:
    interrupted = RunError(code="INTERRUPTED", message="Worker restarted during the run.")
    with session_factory.begin() as session:
        begin_immediate(session)
        runs = list(session.scalars(select(Run).where(Run.status.in_(ACTIVE_STATUSES))))
        for run in runs:
            _finish(session, run, "interrupted", interrupted.message, error=interrupted)
        run_ids = [(run.id, run.mode) for run in runs]
    with session_factory() as session:
        for run_id, mode in run_ids:
            if mode != "mock":
                DockerSandbox(run_id).kill_run()
            cleanup_run_workspace(session, settings.data_dir, run_id)
    return len(run_ids)


def engine_environment(settings: Settings) -> dict[str, str]:
    """Settings the real engine reads from os.environ.

    Settings also loads the repository .env file, which pydantic does not put
    into the process environment; the engine would otherwise see no model key.
    """
    values = {
        "MODEL_PROVIDER": settings.model_provider,
        "MODEL_ID": settings.model_id,
        "MODEL_API_KEY": settings.model_api_key.get_secret_value() if settings.model_api_key else None,
        "MODEL_THINKING_LEVEL": settings.model_thinking_level,
        "PROVIDER_TIMEOUT_SEC": str(settings.provider_timeout_sec),
        "RUN_TIMEOUT_SEC": str(settings.run_timeout_sec),
        "SANDBOX_TIMEOUT_SEC": str(settings.sandbox_timeout_sec),
    }
    return {key: value for key, value in values.items() if value}


def run_child(settings: Settings, run_id: str, runner: Sandbox | None = None) -> None:
    logging.basicConfig(level=logging.INFO)
    engine = build_engine(settings.database_url)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    try:
        with session_factory() as session:
            run = session.get(Run, run_id)
            if run is None or run.status in TERMINAL_RUN_STATUSES:
                return
            request = session.get(RunRequest, run.request_id)
            ports = DbPorts(session_factory, settings.data_dir, run.id, run.project_id)
            reference = reference_path(session, settings, run)
            context = RunContext(
                run_id=run.id,
                project_id=run.project_id,
                prompt=request.prompt,
                image_path=str(reference) if reference is not None else None,
                base_version=ports.get_version(request.base_version_id) if request.base_version_id else None,
                model_id=run.model_id,
            )
            mode = run.mode

        sandbox = runner if runner is not None else (
            UnavailableSandbox() if mode == "mock"
            else DockerSandbox(run_id, availability_ttl=RUN_SANDBOX_TTL_SEC, unavailable_ttl=RUN_SANDBOX_TTL_SEC)
        )
        if isinstance(sandbox, DockerSandbox):
            # Never trust an earlier probe: re-check (and wake Docker) at run start.
            sandbox.available(fresh=True)

        if mode == "mock":
            pipeline = FakePipeline().run_pipeline
        elif mode == "recorded":
            pipeline = FixturePipeline(settings.data_dir, settings.run_timeout_sec).run_pipeline
        else:
            # Only this run's child process gets the values; sandbox containers
            # receive nothing from the host environment.
            os.environ.update(engine_environment(settings))
            try:
                from agents.pipeline import run_pipeline as pipeline
            except ImportError:
                message = "engine not available"
                _finish_worker_error(
                    session_factory, run_id, "failed", message, RunError(code="INTERNAL", message=message)
                )
                return

        outcome = pipeline(context, ports, sandbox)
        parent = multiprocessing.parent_process()
        if parent is not None and not parent.is_alive():
            return
        error = RunError.model_validate(outcome.error) if outcome.error is not None else None
        if error is not None and error.code == "ISOLATION_UNAVAILABLE":
            error.message = _with_isolation_reason(error.message, sandbox.isolation_info())
        with session_factory.begin() as session:
            begin_immediate(session)
            run = session.get(Run, run_id)
            if run is not None:
                _finish(
                    session, run, outcome.status, error.message if error else outcome.status,
                    error=error, outcome=outcome, terminal_event=ports.terminal_event,
                )
    except Exception:
        logger.exception("Pipeline failed for run %s", run_id)
        parent = multiprocessing.parent_process()
        if parent is None or parent.is_alive():
            message = "Pipeline exited unexpectedly."
            _finish_worker_error(session_factory, run_id, "failed", message, RunError(code="INTERNAL", message=message))
    finally:
        engine.dispose()


def _heartbeat(session_factory: sessionmaker[Session], run_id: str) -> bool:
    with session_factory.begin() as session:
        return bool(session.scalar(
            update(Run).where(Run.id == run_id, Run.status.in_(ACTIVE_STATUSES))
            .values(heartbeat_at=utc_now())
            .returning(Run.cancel_requested)
        ))


def _stop_process(process, *, force: bool = False) -> None:
    if process.is_alive():
        if force:
            process.kill()
        else:
            process.terminate()
            process.join(timeout=0.5)
            if process.is_alive():
                process.kill()
    process.join()


def run_once(
    session_factory: sessionmaker[Session], settings: Settings, runner: Sandbox | None = None
) -> str | None:
    run_id = claim_next(session_factory)
    if run_id is None:
        return None

    if runner is None:
        with session_factory() as session:
            if session.get(Run, run_id).mode != "mock":
                runner = DockerSandbox(
                    run_id, availability_ttl=RUN_SANDBOX_TTL_SEC, unavailable_ttl=RUN_SANDBOX_TTL_SEC
                )
    process = multiprocessing.get_context("spawn").Process(target=run_child, args=(settings, run_id, runner))
    started = monotonic()
    planning_checked = False
    cancel_deadline = None
    try:
        process.start()
        while True:
            process.join(timeout=POLL_SECONDS)
            if not process.is_alive():
                message = "Pipeline exited unexpectedly."
                _finish_worker_error(
                    session_factory, run_id, "failed", message, RunError(code="INTERNAL", message=message)
                )
                break

            now = monotonic()
            if not planning_checked and now - started >= PLANNING_EVENT_DELAY_SECONDS:
                _emit_planning_if_silent(session_factory, run_id)
                planning_checked = True
            if _heartbeat(session_factory, run_id):
                if cancel_deadline is None:
                    cancel_deadline = now + CANCEL_GRACE_SECONDS
                elif now >= cancel_deadline:
                    _stop_process(process)
                    _finish_worker_error(session_factory, run_id, "cancelled", "cancelled")
                    break
            elif now - started >= settings.run_timeout_sec:
                _stop_process(process, force=True)
                message = "Run timed out."
                _finish_worker_error(
                    session_factory, run_id, "failed", message, RunError(code="RUN_TIMEOUT", message=message)
                )
                break
    except KeyboardInterrupt:
        if process.pid is not None:
            _stop_process(process)
        message = "Worker stopped during the run."
        _finish_worker_error(session_factory, run_id, "interrupted", message, RunError(code="INTERRUPTED", message=message))
        raise
    except Exception:
        logger.exception("Worker failed for run %s", run_id)
        if process.pid is not None:
            _stop_process(process, force=True)
        message = "Worker could not execute the run."
        _finish_worker_error(session_factory, run_id, "failed", message, RunError(code="INTERNAL", message=message))
    finally:
        process.close()
        if isinstance(runner, DockerSandbox):
            runner.kill_run()
        with session_factory() as session:
            cleanup_run_workspace(session, settings.data_dir, run_id)

    return run_id


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    settings = Settings()
    engine = build_engine(settings.database_url)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)

    def stop_worker(_signum, _frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop_worker)
    try:
        init_db(engine)
        logger.info("Worker ready. Interrupted runs recovered: %d", recover_interrupted(session_factory, settings))
        while True:
            if run_once(session_factory, settings) is None:
                sleep(POLL_SECONDS)
    except KeyboardInterrupt:
        logger.info("Worker stopped.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
