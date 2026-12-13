from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.orm import sessionmaker
from starlette.exceptions import HTTPException

from .api import projects, runs, versions
from .config import Settings
from .db import build_engine, init_db
from .engine.contract import Sandbox
from .sandbox import DockerSandbox
from .schemas import ErrorDetail, ErrorResponse, Health


HTTP_ERROR_CODES = {
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    413: "IMAGE_TOO_LARGE",
    415: "UNSUPPORTED_IMAGE",
    422: "VALIDATION_ERROR",
    501: "NOT_IMPLEMENTED",
}


async def http_error(_request: Request, exc: HTTPException) -> JSONResponse:
    if exc.status_code == 500:
        return await server_error(_request, exc)

    code = HTTP_ERROR_CODES.get(exc.status_code, "HTTP_ERROR")
    details = exc.detail if isinstance(exc.detail, dict) else {"message": str(exc.detail)}
    error = ErrorDetail(
        code=details.get("code", code),
        message=details.get("message", "Request failed."),
        run_id=details.get("run_id"),
    )
    return JSONResponse(
        status_code=exc.status_code,
        content=ErrorResponse(error=error).model_dump(mode="json"),
        headers=exc.headers,
    )


async def validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
    first_error = exc.errors()[0]
    field = ".".join(str(part) for part in first_error["loc"][1:]) or first_error["loc"][0]
    error = ErrorDetail(
        code="VALIDATION_ERROR",
        message=f"{field}: {first_error['msg']}.",
        run_id=None,
    )
    return JSONResponse(status_code=422, content=ErrorResponse(error=error).model_dump(mode="json"))


async def server_error(_request: Request, _exc: Exception) -> JSONResponse:
    error = ErrorDetail(code="INTERNAL", message="Internal server error.", run_id=None)
    return JSONResponse(status_code=500, content=ErrorResponse(error=error).model_dump(mode="json"))


def create_app(settings: Settings | None = None, *, runner: Sandbox | None = None) -> FastAPI:
    config = settings if settings is not None else Settings()
    sandbox = runner if runner is not None else DockerSandbox(availability_ttl=30, unavailable_ttl=5)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = build_engine(config.database_url)
        try:
            init_db(engine)
            app.state.session_factory = sessionmaker(bind=engine, expire_on_commit=False)
            yield
        finally:
            engine.dispose()

    app = FastAPI(
        title="DevLoop",
        lifespan=lifespan,
        responses={500: {"model": ErrorResponse}},
    )
    app.state.settings = config
    app.add_middleware(
        CORSMiddleware,
        allow_origins=config.cors_origins,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", "Idempotency-Key", "Last-Event-ID"],
        expose_headers=["Content-Disposition"],
    )
    app.add_exception_handler(HTTPException, http_error)
    app.add_exception_handler(RequestValidationError, validation_error)
    app.add_exception_handler(Exception, server_error)

    @app.get("/health", tags=["health"])
    def health() -> Health:
        return Health(
            status="ok",
            pipeline_mode="fake" if config.pipeline_mode == "fake" else "real",
            isolation_available=sandbox.available(),
        )

    app.include_router(projects.router)
    app.include_router(runs.router)
    app.include_router(versions.router)
    return app


app = create_app()
