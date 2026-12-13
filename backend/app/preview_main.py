from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import PurePosixPath

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import sessionmaker

from .config import Settings
from .db import DatabaseSession, build_engine, init_db
from .models import Version
from .services.storage import normalize_path, preview_directory, stored_path


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings if settings is not None else Settings()
    ancestors = " ".join(config.cors_origins) or "'none'"
    headers = {
        "Content-Security-Policy": (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; "
            f"frame-ancestors {ancestors}; form-action 'self'; base-uri 'self'"
        ),
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
    }

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = build_engine(config.database_url)
        try:
            init_db(engine)
            app.state.session_factory = sessionmaker(bind=engine)
            yield
        finally:
            engine.dispose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def preview_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.update(headers)
        return response

    @app.get("/v/{version_id}/{path:path}", response_class=FileResponse)
    def serve_preview(version_id: str, path: str, session: DatabaseSession) -> FileResponse:
        if session.get(Version, version_id) is None:
            raise HTTPException(404, "Version not found.")
        directory = preview_directory(config.data_dir, version_id)
        if directory is None:
            raise HTTPException(404, "Preview not found.")
        name = normalize_path(path)
        if name is None:
            raise HTTPException(404, "Preview file not found.")
        file = stored_path(directory, name)
        if file is None:
            raise HTTPException(404, "Preview file not found.")
        if not file.is_file():
            if PurePosixPath(name).suffix:
                raise HTTPException(404, "Preview file not found.")
            file = directory / "index.html"
        response = FileResponse(file)
        if response.media_type not in {"text/html", "application/xhtml+xml"}:
            # Sandboxed preview iframes load Vite assets with an opaque origin.
            response.headers["Access-Control-Allow-Origin"] = "*"
        return response

    return app


app = create_app()
