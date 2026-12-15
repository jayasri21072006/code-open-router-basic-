"""Document endpoints (§9.2 #7, #8, #9, #10, #11, #12; Task 02.6 wiring).

Flow for uploads: validate+store immutable original (utils.file_storage) →
parse/extract from the stored file → register document (+ resume version /
JD snapshot) and flip the project's active pointers in one DB transaction →
return the locked §9.4 wrapper. Any parse/validation failure deletes the
just-stored file and registers nothing — a rejected upload leaves no trace.

Error mapping (Task 03 parser errors → §9.7; parser ``details`` are never
echoed to clients): UNSUPPORTED_MEDIA_TYPE→415; CORRUPT_DOCUMENT→422;
ENCRYPTED_PDF→422 CORRUPT_DOCUMENT (password-specific message);
EMPTY_RESUME→422; SCANNED_PDF_UNSUPPORTED→422; DEPENDENCY_MISSING→500.
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile
from sqlalchemy import delete as sa_delete
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from backend.document_engine.layout_preserver import ResumeParseError
from backend.models.database import get_db
from backend.models.orm_models import AnalysisReport, Document, ResumeVersion
from backend.models.schemas import (
    DocumentListResponse,
    DocumentResponse,
    JdCreateResponse,
    JdTextCreate,
    ParsedJDResponse,
    ParsedResumeResponse,
    ResumeUploadResponse,
    Warning,
)
from backend.routes.projects import get_project_or_404
from backend.services.resume_parser import parse_resume
from backend.utils.errors import (
    AppError,
    AppValidationError,
    CorruptDocumentError,
    DocumentNotFoundError,
    EmptyResumeError,
    JdNotFoundError,
    ScannedPdfUnsupportedError,
    UnsupportedMediaTypeError,
)
from backend.utils.file_storage import StoredUpload

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects/{project_id}/documents", tags=["documents"])
# §9.2 #9 lives outside /documents: POST /projects/{project_id}/jd/text
jd_router = APIRouter(prefix="/projects/{project_id}/jd", tags=["documents"])


def _get_document_or_404(db: Session, project_id: str, document_id: str) -> Document:
    """Scoped lookup: an id belonging to another project is a 404 (§9.7)."""
    document = db.get(Document, document_id)
    if document is None or document.project_id != project_id:
        raise DocumentNotFoundError()
    return document


def _warnings_from_parsed(parsed: dict) -> list[dict]:
    return [
        {"code": str(w.get("code")), "message": str(w.get("message", ""))}
        for w in (parsed.get("warnings") or [])
        if isinstance(w, dict) and w.get("code")
    ]


def map_parse_error(exc: ResumeParseError) -> AppError:
    """Task 03 parser error → user-safe §9.7 AppError (details stripped)."""
    code = getattr(exc, "code", "")
    logger.warning("Resume/JD parse failed: code=%s", code)
    if code == "UNSUPPORTED_MEDIA_TYPE":
        return UnsupportedMediaTypeError(
            "This file type is not supported for a resume. Please upload a PDF or DOCX resume."
        )
    if code == "ENCRYPTED_PDF":
        return CorruptDocumentError(
            "This document is password-protected and could not be read. "
            "Please upload an unlocked copy."
        )
    if code == "EMPTY_RESUME":
        return EmptyResumeError()
    if code == "SCANNED_PDF_UNSUPPORTED":
        return ScannedPdfUnsupportedError()
    if code == "DEPENDENCY_MISSING":
        return AppError(status_code=500, code="INTERNAL_ERROR")
    # CORRUPT_DOCUMENT and any other parser failure: same locked code.
    return CorruptDocumentError()


def _store_upload_file(
    db: Session, request: Request, project_id: str, kind: str, file: UploadFile
) -> tuple[object, StoredUpload]:
    """Project 404 check, then validated immutable storage. No DB writes."""
    project = get_project_or_404(db, project_id)
    stored: StoredUpload = request.app.state.file_storage.save_upload(
        project_id=project.id,
        kind=kind,
        filename=file.filename,
        content_type=file.content_type,
        stream=file.file,
    )
    return project, stored


def _new_document(project_id: str, kind: str, stored: StoredUpload, **extra) -> Document:
    return Document(
        project_id=project_id,
        kind=kind,
        source_type="upload",
        original_filename=stored.original_filename,
        stored_path=stored.stored_path,
        media_type=stored.media_type,
        extension=stored.extension,
        size_bytes=stored.size_bytes,
        sha256=stored.sha256,
        **extra,
    )


# --- Resume upload (#7) ----------------------------------------------------------


@router.post("/resume", response_model=ResumeUploadResponse, status_code=201)
def upload_resume(
    request: Request,
    project_id: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> ResumeUploadResponse:
    storage = request.app.state.file_storage
    project, stored = _store_upload_file(db, request, project_id, "resume", file)
    abs_path = storage.absolute_path(stored.stored_path)

    # Capture-then-cleanup: deleting inside the except block can fail on
    # Windows while parser frames (and their open file handles) are alive.
    parse_exc: ResumeParseError | None = None
    parsed: dict | None = None
    try:
        parsed = parse_resume(str(abs_path))
    except ResumeParseError as exc:
        parse_exc = exc
    except BaseException:
        storage.remove_document_file(stored.stored_path)
        raise
    if parse_exc is not None:
        mapped = map_parse_error(parse_exc)
        # Break exception-chain references: the parser's traceback/cause
        # graph can pin a half-open PyMuPDF handle, blocking unlink (Win32).
        parse_exc.__traceback__ = None
        parse_exc.__cause__ = None
        parse_exc.__context__ = None
        del parse_exc
        storage.remove_document_file(stored.stored_path)
        raise mapped from None
    assert parsed is not None

    warnings = _warnings_from_parsed(parsed)
    document = _new_document(
        project.id,
        "resume",
        stored,
        raw_text=parsed.get("plain_text") or "",
        warnings_json=warnings or None,
    )
    db.add(document)
    try:
        db.flush()  # document.id before version/pointer FKs
        next_number = (
            db.scalar(
                select(func.max(ResumeVersion.version_number)).where(
                    ResumeVersion.project_id == project.id
                )
            )
            or 0
        ) + 1
        version = ResumeVersion(
            project_id=project.id,
            source_document_id=document.id,
            created_by="upload",
            source_format=parsed.get("source_format") or stored.extension,
            is_reconstructed=bool(parsed.get("is_reconstructed", False)),
            parsed_resume_json=parsed,
            plain_text=parsed.get("plain_text") or "",
            version_number=int(next_number),
        )
        db.add(version)
        db.flush()  # version.id before project pointer
        project.active_resume_document_id = document.id
        project.current_resume_version_id = version.id
        db.commit()
        db.refresh(document)
        db.refresh(version)
    except BaseException:
        db.rollback()
        storage.remove_document_file(stored.stored_path)
        raise

    return ResumeUploadResponse(
        document=DocumentResponse.from_document(document),
        resume=ParsedResumeResponse.from_version(version),
        warnings=[Warning(**w) for w in warnings],
    )


# --- JD file upload (#8) + JD text (#9) -------------------------------------------


def _extract_jd_text(abs_path: Path, extension: str | None) -> str:
    """Extract JD text from a stored file (PDF via pdf_editor utilities)."""
    if extension == "pdf":
        from backend.document_engine.pdf_editor import extract_pdf_text

        return extract_pdf_text(str(abs_path))
    if extension == "docx":
        from docx import Document as DocxDocument

        doc = DocxDocument(str(abs_path))
        parts: list[str] = [p.text for p in doc.paragraphs if p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                for cell in row.cells:
                    if cell.text.strip():
                        parts.append(cell.text.strip())
        return "\n".join(parts)
    # txt (validated UTF-8 at upload time)
    return abs_path.read_text(encoding="utf-8")


def _parse_jd_or_422(text: str, title: str | None = None) -> dict:
    from backend.services.jd_parser import parse_jd

    if not text or not text.strip():
        raise AppValidationError(
            "This job description appears to be empty. Please provide the job description text."
        )
    return parse_jd(text, title=title)


@router.post("/jd", response_model=JdCreateResponse, status_code=201)
def upload_jd_file(
    request: Request,
    project_id: str,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> JdCreateResponse:
    storage = request.app.state.file_storage
    project, stored = _store_upload_file(db, request, project_id, "jd", file)
    abs_path = storage.absolute_path(stored.stored_path)

    # Capture-then-cleanup (see upload_resume): handles must be released
    # before unlinking on Windows.
    jd_exc: BaseException | None = None
    text = ""
    parsed_jd: dict | None = None
    try:
        text = _extract_jd_text(abs_path, stored.extension)
        parsed_jd = _parse_jd_or_422(text)
    except BaseException as exc:  # mapped below, after cleanup
        jd_exc = exc
    if jd_exc is not None:
        mapped_jd = map_parse_error(jd_exc) if isinstance(jd_exc, ResumeParseError) else None
        # Break exception-chain references before unlink (see upload_resume).
        jd_exc.__traceback__ = None
        jd_exc.__cause__ = None
        jd_exc.__context__ = None
        storage.remove_document_file(stored.stored_path)
        if mapped_jd is not None:
            raise mapped_jd from None
        if isinstance(jd_exc, AppError):
            raise jd_exc
        # Unreadable DOCX/PDF internals (bad zip, encrypted, ...) → corrupt.
        logger.warning("JD text extraction failed for extension=%s", stored.extension, exc_info=True)
        raise CorruptDocumentError() from None
    assert parsed_jd is not None

    document = _new_document(
        project.id,
        "jd",
        stored,
        raw_text=parsed_jd.get("raw_text") or text,
        parsed_jd_json=parsed_jd,
    )
    db.add(document)
    try:
        db.flush()
        project.active_jd_document_id = document.id
        db.commit()
        db.refresh(document)
    except BaseException:
        db.rollback()
        storage.remove_document_file(stored.stored_path)
        raise

    return JdCreateResponse(
        document=DocumentResponse.from_document(document),
        jd=ParsedJDResponse.from_document(document, parsed_jd),
        warnings=[],
    )


@jd_router.post("/text", response_model=JdCreateResponse, status_code=201)
def submit_jd_text(
    project_id: str,
    payload: JdTextCreate,
    db: Session = Depends(get_db),
) -> JdCreateResponse:
    project = get_project_or_404(db, project_id)
    if not payload.raw_text or not payload.raw_text.strip():
        raise AppValidationError("Please paste the job description text.")
    title = payload.title.strip() if payload.title and payload.title.strip() else None
    parsed_jd = _parse_jd_or_422(payload.raw_text, title=title)

    document = Document(
        project_id=project.id,
        kind="jd",
        source_type="text",
        original_filename=None,
        stored_path=None,
        media_type=None,
        extension=None,
        size_bytes=len(payload.raw_text.encode("utf-8")),
        sha256=None,
        raw_text=parsed_jd.get("raw_text") or payload.raw_text,
        parsed_jd_json=parsed_jd,
        warnings_json=None,
    )
    db.add(document)
    try:
        db.flush()
        project.active_jd_document_id = document.id
        db.commit()
        db.refresh(document)
    except BaseException:
        db.rollback()
        raise

    return JdCreateResponse(
        document=DocumentResponse.from_document(document),
        jd=ParsedJDResponse.from_document(document, parsed_jd),
        warnings=[],
    )


@jd_router.get("", response_model=ParsedJDResponse)
def get_active_jd(project_id: str, db: Session = Depends(get_db)) -> ParsedJDResponse:
    """Additive GET (Task 10.1): active JD's parsed view for panel refresh.

    Snapshot-first (``documents.parsed_jd_json``); legacy rows without a
    snapshot are re-parsed from ``raw_text`` and the snapshot repopulated.
    """
    from backend.routes.analysis import _parsed_jd_for

    project = get_project_or_404(db, project_id)
    if not project.active_jd_document_id:
        raise JdNotFoundError()
    document = db.get(Document, project.active_jd_document_id)
    if document is None or document.project_id != project_id or document.kind != "jd":
        raise JdNotFoundError()
    parsed_jd = _parsed_jd_for(document)
    if parsed_jd is None:
        raise JdNotFoundError()
    if not isinstance(document.parsed_jd_json, dict):
        document.parsed_jd_json = parsed_jd
        db.commit()
        db.refresh(document)
    return ParsedJDResponse.from_document(document, parsed_jd)


# --- List / get / delete (#10, #11, #12) -------------------------------------------


@router.get("", response_model=DocumentListResponse)
def list_documents(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> DocumentListResponse:
    get_project_or_404(db, project_id)
    total = (
        db.scalar(
            select(func.count()).select_from(Document).where(Document.project_id == project_id)
        )
        or 0
    )
    stmt = (
        select(Document)
        .where(Document.project_id == project_id)
        .order_by(Document.created_at.desc(), Document.id.desc())
        .limit(limit)
        .offset(offset)
    )
    documents = db.scalars(stmt).all()
    return DocumentListResponse(
        items=[DocumentResponse.from_document(d) for d in documents],
        total=int(total),
        limit=limit,
        offset=offset,
    )


@router.get("/{document_id}", response_model=DocumentResponse)
def get_document(
    project_id: str, document_id: str, db: Session = Depends(get_db)
) -> DocumentResponse:
    get_project_or_404(db, project_id)
    return DocumentResponse.from_document(_get_document_or_404(db, project_id, document_id))


@router.delete("/{document_id}", status_code=204)
def delete_document(
    project_id: str,
    document_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> Response:
    project = get_project_or_404(db, project_id)
    document = _get_document_or_404(db, project_id, document_id)

    # Versions sourced from this document cannot outlive it (FK); §9.2 #12
    # deletes the active resume's versions with it. Deleting the current
    # version's source also clears the current-version pointer.
    sourced_versions = (
        db.scalars(select(ResumeVersion).where(ResumeVersion.source_document_id == document.id)).all()
    )
    sourced_ids = {v.id for v in sourced_versions}
    # Analysis reports referencing this document (as JD) or any version
    # sourced from it (as resume) must go first (plain FKs, §10.2).
    report_conditions = [AnalysisReport.jd_document_id == document.id]
    if sourced_ids:
        report_conditions.append(AnalysisReport.resume_version_id.in_(sourced_ids))
    db.execute(sa_delete(AnalysisReport).where(or_(*report_conditions)))
    if project.current_resume_version_id in sourced_ids:
        project.current_resume_version_id = None
    if project.active_resume_document_id == document.id:
        project.active_resume_document_id = None
    if project.active_jd_document_id == document.id:
        project.active_jd_document_id = None
    for version in sourced_versions:
        db.delete(version)
    stored_path = document.stored_path
    db.delete(document)
    db.commit()
    request.app.state.file_storage.remove_document_file(stored_path)
    return Response(status_code=204)
