"""FastAPI application factory (ARCHITECTURE.md §9, §10).

Mounts the versioned API under ``/api/v1``, locks CORS to the configured
frontend origin, and maps every error to the §9.7 envelope — FastAPI's
default error shape is never exposed (§9.1). No business logic lives here.

Run locally with::

    uvicorn backend.main:app --host 127.0.0.1 --port 8000
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from backend.config import Settings, get_settings
from backend.models.database import build_engine, build_session_factory, init_db
from backend.models.schemas import HealthResponse
from backend.routes import analysis, chat, documents, edit_plans, generation, projects, resume
from backend.utils.errors import AppError, InternalError
from backend.utils.file_storage import FileStorage

logger = logging.getLogger(__name__)

_API_PREFIX = "/api/v1"


def _libreoffice_available(settings: Settings) -> bool:
    if settings.libreoffice_path:
        return Path(settings.libreoffice_path).is_file()
    return shutil.which("soffice") is not None or shutil.which("libreoffice") is not None


def _error_response(status_code: int, code: str, message: str, details: dict | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={"error": {"code": code, "message": message, "details": details or {}}},
    )


async def _app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.to_envelope())


async def _validation_error_handler(_request: Request, exc: RequestValidationError) -> JSONResponse:
    # loc/msg/type only — never echo submitted values (may contain doc text).
    fields = [
        {
            "loc": [str(part) for part in err.get("loc", ())],
            "message": err.get("msg", "Invalid value."),
            "type": err.get("type", "value_error"),
        }
        for err in exc.errors()
    ]
    return _error_response(
        422,
        "VALIDATION_ERROR",
        "Some input was invalid. Please check and try again.",
        {"fields": fields},
    )


_HTTP_CODE_BY_STATUS = {
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
}


async def _http_error_handler(_request: Request, exc: StarletteHTTPException) -> JSONResponse:
    code = _HTTP_CODE_BY_STATUS.get(exc.status_code, "HTTP_ERROR")
    message = {
        404: "The requested resource does not exist.",
        405: "This action is not supported for this resource.",
    }.get(exc.status_code, "The request could not be completed.")
    return _error_response(exc.status_code, code, message)


async def _unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
    # Detail is logged server-side only; the client sees a safe message.
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    err = InternalError()
    return JSONResponse(status_code=err.status_code, content=err.to_envelope())


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the FastAPI app. ``settings`` overrides env config (tests)."""
    settings = settings or get_settings()

    engine = build_engine(settings.database_url)
    init_db(engine)
    session_factory = build_session_factory(engine)
    file_storage = FileStorage(
        storage_dir=settings.storage_dir, max_upload_bytes=settings.max_upload_bytes
    )
    file_storage.uploads_dir.mkdir(parents=True, exist_ok=True)
    file_storage.generated_dir.mkdir(parents=True, exist_ok=True)

    application = FastAPI(
        title="AI Resume Architect",
        version=settings.app_version,
    )
    application.state.settings = settings
    application.state.engine = engine
    application.state.session_factory = session_factory
    application.state.file_storage = file_storage

    application.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.frontend_origin],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Accept", "Authorization"],
    )

    application.add_exception_handler(AppError, _app_error_handler)
    application.add_exception_handler(RequestValidationError, _validation_error_handler)
    application.add_exception_handler(StarletteHTTPException, _http_error_handler)
    application.add_exception_handler(Exception, _unhandled_error_handler)

    @application.get(f"{_API_PREFIX}/health", response_model=HealthResponse, tags=["health"])
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            version=settings.app_version,
            gemini_configured=settings.gemini_configured,
            libreoffice_available=_libreoffice_available(settings),
        )

    application.include_router(projects.router, prefix=_API_PREFIX)
    application.include_router(documents.router, prefix=_API_PREFIX)
    application.include_router(documents.jd_router, prefix=_API_PREFIX)
    application.include_router(resume.router, prefix=_API_PREFIX)
    application.include_router(analysis.router, prefix=_API_PREFIX)
    application.include_router(edit_plans.router, prefix=_API_PREFIX)
    application.include_router(generation.router, prefix=_API_PREFIX)
    application.include_router(chat.router, prefix=_API_PREFIX)

    frontend_dist = Path(__file__).resolve().parent.parent / "frontend" / "dist"
    if frontend_dist.is_dir():
        application.mount("/", StaticFiles(directory=str(frontend_dist), html=True), name="frontend")

    return application


app = create_app()
