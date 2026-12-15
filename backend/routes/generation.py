"""Generation + generated-file endpoints (§9.2 #23–#27; §9.6).

Persistence/tokens are owned here (ARCH §10.2): every POST /generation call
writes a ``generation_attempts`` row — including hard failures
(500 ``DOCUMENT_GENERATION_FAILED``) — and, when the generator produced
files, ``generated_files`` rows with relative paths + streaming SHA-256.
Download tokens are issued **only** on ``succeeded`` outcomes; only their
SHA-256 hash + expiry are stored (§10), so list/get responses always carry
null URLs (raw tokens exist solely in the POST response).

Token resolution (§9.6): missing/wrong token → 403 ``TOKEN_INVALID``;
expired → 410 ``TOKEN_EXPIRED``; DOCX preview → 409 ``PREVIEW_PDF_ONLY``
(checked after token validation). A file row whose artifact is missing on
disk resolves to 404 ``GENERATED_FILE_NOT_FOUND``.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models.database import get_db
from backend.models.orm_models import Document, GeneratedFile, GenerationAttempt, ResumeVersion
from backend.models.schemas import (
    GeneratedFileListResponse,
    GeneratedFileResponse,
    GenerationCreate,
    GenerationOverflow,
    GenerationResponse,
    OverflowSection,
    Warning,
)
from backend.routes.projects import get_project_or_404
from backend.services.document_generator import (
    GenerationError,
    generate,
    generate_from_parsed_pdf,
)
from backend.utils.errors import (
    DocumentGenerationFailedError,
    DocumentRendererUnavailableError,
    GeneratedFileNotFoundError,
    PreviewPdfOnlyError,
    ResumeRequiredError,
    ResumeVersionNotFoundError,
    TokenExpiredError,
    TokenInvalidError,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects/{project_id}", tags=["generation"])

_MEDIA_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def _warnings(raw) -> list[Warning]:  # noqa: ANN001
    return [
        Warning(code=str(w["code"]), message=str(w.get("message", "")))
        for w in (raw or [])
        if isinstance(w, dict) and w.get("code")
    ]


def _hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _as_aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def _relative_stored_path(storage_root: Path, abs_path: Path) -> str:  # noqa: ANN001
    return abs_path.resolve().relative_to(storage_root.resolve()).as_posix()


def _resolve_version(db: Session, project_id: str, version_id: str | None) -> ResumeVersion:
    if version_id:
        version = db.get(ResumeVersion, version_id)
        if version is None or version.project_id != project_id:
            raise ResumeVersionNotFoundError()
        return version
    project = get_project_or_404(db, project_id)
    if not project.current_resume_version_id:
        raise ResumeRequiredError()
    version = db.get(ResumeVersion, project.current_resume_version_id)
    if version is None or version.project_id != project_id:
        raise ResumeRequiredError()
    return version


def _log_stage(attempt_id: str, project_id: str, stage: str, **fields: object) -> None:
    """Structured stage log (server-side only; counts/statuses, no doc text)."""
    extra = " ".join(f"{key}={value}" for key, value in fields.items())
    logger.info("generation attempt=%s project=%s stage=%s %s", attempt_id, project_id, stage, extra)


def _failure_category(code: str | None, fallback_stage: str) -> tuple[str, str, str]:
    """(stage, reason_code, safe message) for a generation failure.

    Kept category-specific and user-safe: no paths, no document text, no
    exception internals. The 500 code stays DOCUMENT_GENERATION_FAILED
    for compatibility; details carry {stage, reason_code}.
    """
    if code == "CONTENT_EQUIVALENCE_FAILED":
        return (
            "validate",
            "equivalence",
            "The generated PDF and DOCX contents do not match, so generation was stopped. "
            "Your original resume is unchanged — please try again.",
        )
    if code == "CORRUPT_DOCUMENT":
        return (
            "prepare_docx",
            "corrupt_working_copy",
            "The resume file for this version could not be read for generation. "
            "Your original resume is unchanged — please re-upload the file and try again.",
        )
    if code == "LIBREOFFICE_UNAVAILABLE":
        return (
            "render_pdf",
            "libreoffice_unavailable",
            "LibreOffice is required to render the PDF from the final DOCX and verify its page count. "
            "Install LibreOffice or set LIBREOFFICE_PATH, restart the backend, and try again.",
        )
    if code in ("DEPENDENCY_MISSING", "DOCUMENT_GENERATION_FAILED"):
        return (
            "render_pdf",
            "pdf_render",
            "The PDF could not be built from your resume content. "
            "Your DOCX is unchanged — please try again.",
        )
    if code == "EMPTY_RESUME":
        return (
            "prepare_docx",
            "empty_resume",
            "This resume version has no readable content to generate from. "
            "Please re-upload your resume.",
        )
    if code == "INVALID_PARSED_RESUME":
        return (
            "prepare_docx",
            "validation",
            "This resume version could not be prepared for generation. "
            "Please re-upload your resume and try again.",
        )
    return (
        fallback_stage,
        "internal",
        "Generation hit a problem while processing this version. "
        "Your original resume is unchanged — please try again.",
    )


def _persist_failed_attempt(
    db: Session,
    attempt_id: str,
    project_id: str,
    version_id: str,
    allow_unverified: bool,
    code: str,
    stage: str,
    reason_code: str,
) -> None:
    db.add(
        GenerationAttempt(
            id=attempt_id,
            project_id=project_id,
            resume_version_id=version_id,
            status="failed",
            allow_unverified=allow_unverified,
            result_json={"error_code": code, "stage": stage, "reason_code": reason_code},
        )
    )
    db.commit()


@router.post("/generation", response_model=GenerationResponse, status_code=201)
def create_generation(
    request: Request,
    project_id: str,
    payload: GenerationCreate,
    db: Session = Depends(get_db),
) -> GenerationResponse:
    settings = request.app.state.settings
    storage = request.app.state.file_storage
    project = get_project_or_404(db, project_id)
    attempt_id = str(uuid.uuid4())
    stage = "resolve_version"
    version = _resolve_version(db, project_id, payload.resume_version_id)
    parsed_internal = version.parsed_resume_json
    out_dir = storage.project_generated_dir(project.id)
    _log_stage(
        attempt_id,
        project.id,
        stage,
        version_id=version.id,
        source_format=version.source_format,
        has_working_path=bool(version.working_path),
    )
    stage = "prepare_docx"

    try:
        if version.working_path:
            working_abs = storage.absolute_path(version.working_path)
            if not working_abs.is_file():
                raise GenerationError("Working DOCX for this version was not found.", code="CORRUPT_DOCUMENT")
            outcome = generate(
                str(working_abs),
                parsed_internal,
                str(out_dir),
                allow_unverified=payload.allow_unverified,
                project_id=project.id,
                resume_version_id=version.id,
                attempt_id=attempt_id,
            )
        elif version.source_format == "pdf":
            document = db.get(Document, version.source_document_id)
            if document is None or not document.stored_path:
                raise GenerationError("Source PDF for this version was not found.", code="CORRUPT_DOCUMENT")
            outcome = generate_from_parsed_pdf(
                parsed_internal,
                str(storage.absolute_path(document.stored_path)),
                str(out_dir),
                allow_unverified=payload.allow_unverified,
                project_id=project.id,
                resume_version_id=version.id,
                attempt_id=attempt_id,
            )
        else:
            document = db.get(Document, version.source_document_id)
            if document is None or not document.stored_path:
                raise GenerationError("Source DOCX for this version was not found.", code="CORRUPT_DOCUMENT")
            outcome = generate(
                str(storage.absolute_path(document.stored_path)),
                parsed_internal,
                str(out_dir),
                allow_unverified=payload.allow_unverified,
                project_id=project.id,
                resume_version_id=version.id,
                attempt_id=attempt_id,
            )
    except GenerationError as exc:
        code = getattr(exc, "code", "DOCUMENT_GENERATION_FAILED") or "DOCUMENT_GENERATION_FAILED"
        err_stage, reason_code, message = _failure_category(code, stage)
        logger.warning(
            "generation failed attempt=%s project=%s stage=%s reason_code=%s error_code=%s exc_type=%s",
            attempt_id,
            project_id,
            err_stage,
            reason_code,
            code,
            type(exc).__name__,
        )
        _persist_failed_attempt(
            db, attempt_id, project.id, version.id, payload.allow_unverified, code, err_stage, reason_code
        )
        if code == "LIBREOFFICE_UNAVAILABLE":
            raise DocumentRendererUnavailableError(
                message,
                details={"stage": err_stage, "reason_code": reason_code},
            ) from None
        raise DocumentGenerationFailedError(
            message, details={"stage": err_stage, "reason_code": reason_code}
        ) from None
    except BaseException as exc:
        if isinstance(exc, Exception):
            err_stage, reason_code, message = _failure_category("INTERNAL_ERROR", stage)
            logger.exception(
                "generation crashed attempt=%s project=%s stage=%s reason_code=%s exc_type=%s",
                attempt_id,
                project_id,
                err_stage,
                reason_code,
                type(exc).__name__,
            )
            _persist_failed_attempt(
                db, attempt_id, project.id, version.id, payload.allow_unverified, "INTERNAL_ERROR", err_stage, reason_code
            )
            raise DocumentGenerationFailedError(
                message, details={"stage": err_stage, "reason_code": reason_code}
            ) from None
        raise

    _log_stage(
        attempt_id,
        project.id,
        "render_pdf",
        renderer="reportlab" if (outcome.get("metadata") or {}).get("fallback_pdf") else "libreoffice",
        source_format=version.source_format,
    )
    _log_stage(
        attempt_id,
        project.id,
        "validate",
        status=outcome.get("status"),
        validation_status=outcome.get("validation_status"),
        files=",".join(
            f"{f.get('format')}:{f.get('validation_status')}:pages={f.get('page_count')}"
            for f in (outcome.get("files") or [])
        ),
    )
    stage = "persist"

    # Persist attempt + file rows; issue tokens only on succeeded (§9.6).
    succeeded = outcome.get("status") == "succeeded"
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=settings.download_token_ttl_minutes)
    attempt = GenerationAttempt(
        id=attempt_id,
        project_id=project.id,
        resume_version_id=version.id,
        status=outcome.get("status") or "failed",
        allow_unverified=payload.allow_unverified,
        result_json={
            "validation_status": outcome.get("validation_status"),
            "required_user_action": outcome.get("required_user_action"),
            "overflow": outcome.get("overflow"),
            "warnings": outcome.get("warnings") or [],
            # Per-format status kept separate (§9.6): a PDF-render problem
            # must never masquerade as a succeeded DOCX-only outcome.
            "files": [
                {
                    "format": f.get("format"),
                    "page_count": f.get("page_count"),
                    "validation_status": f.get("validation_status"),
                }
                for f in (outcome.get("files") or [])
            ],
        },
    )
    db.add(attempt)
    db.flush()

    validation_blob = (outcome.get("metadata") or {}).get("validation")
    raw_tokens: dict[str, str] = {}
    file_rows: list[GeneratedFile] = []
    for entry in outcome.get("files") or []:
        abs_path = Path(entry["path"])
        row = GeneratedFile(
            id=str(entry.get("id") or uuid.uuid4()),
            project_id=project.id,
            generation_id=attempt_id,
            resume_version_id=version.id,
            format=str(entry.get("format")),
            stored_path=_relative_stored_path(storage.storage_dir, abs_path),
            size_bytes=int(entry.get("size_bytes") or abs_path.stat().st_size),
            sha256=storage.sha256_file(abs_path),
            page_count=entry.get("page_count"),
            validation_status=str(entry.get("validation_status") or "unverified"),
            validation_details_json=validation_blob,
        )
        if succeeded:
            raw_token = secrets.token_urlsafe(32)
            row.download_token_hash = _hash_token(raw_token)
            row.token_expires_at = expires_at
            raw_tokens[row.id] = raw_token
        db.add(row)
        file_rows.append(row)
    _log_stage(attempt_id, project.id, stage, files=len(file_rows), tokens_issued=succeeded)
    db.commit()
    db.refresh(attempt)

    overflow = None
    if isinstance(outcome.get("overflow"), dict):
        raw_overflow = outcome["overflow"]
        overflow = GenerationOverflow(
            message=str(raw_overflow.get("message") or ""),
            longest_sections=[
                OverflowSection(
                    section_type=s.get("section_type"),
                    heading=s.get("heading"),
                    word_count=int(s.get("word_count") or 0),
                )
                for s in (raw_overflow.get("longest_sections") or [])
                if isinstance(s, dict)
            ],
        )
    return GenerationResponse(
        id=attempt.id,
        project_id=project.id,
        resume_version_id=version.id,
        status=str(outcome.get("status")),
        validation_status=str(outcome.get("validation_status")),
        required_user_action=outcome.get("required_user_action"),
        files=[
            GeneratedFileResponse.from_generated_file(row, raw_token=raw_tokens.get(row.id))
            for row in file_rows
        ],
        overflow=overflow,
        warnings=_warnings(outcome.get("warnings")),
        created_at=attempt.created_at,
    )


def _get_generated_file_or_404(db: Session, project_id: str, file_id: str) -> GeneratedFile:
    row = db.get(GeneratedFile, file_id)
    if row is None or row.project_id != project_id:
        raise GeneratedFileNotFoundError()
    return row


@router.get("/generated-files", response_model=GeneratedFileListResponse)
def list_generated_files(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> GeneratedFileListResponse:
    get_project_or_404(db, project_id)
    total = (
        db.scalar(
            select(func.count())
            .select_from(GeneratedFile)
            .where(GeneratedFile.project_id == project_id)
        )
        or 0
    )
    stmt = (
        select(GeneratedFile)
        .where(GeneratedFile.project_id == project_id)
        .order_by(GeneratedFile.created_at.desc(), GeneratedFile.id.desc())
        .limit(limit)
        .offset(offset)
    )
    rows = db.scalars(stmt).all()
    return GeneratedFileListResponse(
        items=[GeneratedFileResponse.from_generated_file(r) for r in rows],
        total=int(total),
        limit=limit,
        offset=offset,
    )


@router.get("/generated-files/{file_id}", response_model=GeneratedFileResponse)
def get_generated_file(
    project_id: str, file_id: str, db: Session = Depends(get_db)
) -> GeneratedFileResponse:
    get_project_or_404(db, project_id)
    row = _get_generated_file_or_404(db, project_id, file_id)
    return GeneratedFileResponse.from_generated_file(row)


def _serve_file(
    request: Request,
    db: Session,
    project_id: str,
    file_id: str,
    token: str | None,
    *,
    preview: bool,
) -> FileResponse:
    get_project_or_404(db, project_id)
    row = _get_generated_file_or_404(db, project_id, file_id)
    if not token or not row.download_token_hash:
        raise TokenInvalidError()
    if not hmac.compare_digest(_hash_token(token), row.download_token_hash):
        raise TokenInvalidError()
    expires = _as_aware(row.token_expires_at)
    if expires is not None and datetime.now(timezone.utc) > expires:
        raise TokenExpiredError()
    if preview and row.format != "pdf":
        raise PreviewPdfOnlyError()
    storage = request.app.state.file_storage
    abs_path = storage.absolute_path(row.stored_path)
    if not abs_path.is_file():
        raise GeneratedFileNotFoundError()
    filename = f"resume.{row.format}"
    if preview:
        return FileResponse(
            str(abs_path),
            media_type=_MEDIA_TYPES.get(row.format, "application/octet-stream"),
            headers={"Content-Disposition": f'inline; filename="{filename}"'},
        )
    return FileResponse(
        str(abs_path),
        media_type=_MEDIA_TYPES.get(row.format, "application/octet-stream"),
        filename=filename,
    )


@router.get("/generated-files/{file_id}/download")
def download_generated_file(
    request: Request,
    project_id: str,
    file_id: str,
    token: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> FileResponse:
    return _serve_file(request, db, project_id, file_id, token, preview=False)


@router.get("/generated-files/{file_id}/preview")
def preview_generated_file(
    request: Request,
    project_id: str,
    file_id: str,
    token: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> FileResponse:
    return _serve_file(request, db, project_id, file_id, token, preview=True)
