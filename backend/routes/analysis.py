"""Resume<->JD analysis endpoints (§9.2 #16, #17, #18).

Deterministic only (Task 05 analyzer): no Gemini is involved in scoring.
The full analyzer dict is persisted verbatim as the audit copy in
``analysis_reports.report_json`` (§10.2) and mapped 1:1 (plus the analyzer's
additive string-list views) by ``AnalysisReportResponse.from_report``.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models.database import get_db
from backend.models.orm_models import AnalysisReport, Document, ResumeVersion
from backend.models.schemas import (
    AnalysisCreate,
    AnalysisListResponse,
    AnalysisReportResponse,
)
from backend.routes.projects import get_project_or_404
from backend.services.resume_analyzer import match_resume_jd
from backend.utils.errors import (
    AnalysisNotFoundError,
    DocumentNotFoundError,
    JdRequiredError,
    ResumeRequiredError,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects/{project_id}/analysis", tags=["analysis"])


def _parsed_jd_for(document: Document) -> dict | None:
    """Stored ParsedJD snapshot; re-parse raw_text for pre-02.6 rows."""
    if isinstance(document.parsed_jd_json, dict) and document.parsed_jd_json:
        return document.parsed_jd_json
    if document.raw_text and document.raw_text.strip():
        from backend.services.jd_parser import parse_jd

        return parse_jd(document.raw_text)
    return None


def _resolve_jd(db: Session, project_id: str, jd_document_id: str | None) -> Document:
    project = get_project_or_404(db, project_id)
    if jd_document_id:
        document = db.get(Document, jd_document_id)
        if document is None or document.project_id != project_id or document.kind != "jd":
            raise DocumentNotFoundError()
        return document
    if not project.active_jd_document_id:
        raise JdRequiredError()
    document = db.get(Document, project.active_jd_document_id)
    if document is None or document.project_id != project_id:
        raise JdRequiredError()
    return document


@router.post("", response_model=AnalysisReportResponse, status_code=201)
def run_analysis(
    project_id: str,
    payload: AnalysisCreate | None = Body(default=None),
    db: Session = Depends(get_db),
) -> AnalysisReportResponse:
    project = get_project_or_404(db, project_id)
    if not project.current_resume_version_id:
        raise ResumeRequiredError()
    version = db.get(ResumeVersion, project.current_resume_version_id)
    if version is None or version.project_id != project_id:
        raise ResumeRequiredError()

    jd_document = _resolve_jd(db, project_id, payload.jd_document_id if payload else None)
    parsed_jd = _parsed_jd_for(jd_document)
    if parsed_jd is None:
        raise JdRequiredError()

    result = match_resume_jd(version.parsed_resume_json, parsed_jd)
    report = AnalysisReport(
        project_id=project.id,
        resume_version_id=version.id,
        jd_document_id=jd_document.id,
        compatibility_score=float(result.get("compatibility_score") or 0.0),
        report_json=result,
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return AnalysisReportResponse.from_report(report)


@router.get("/latest", response_model=AnalysisReportResponse)
def get_latest_analysis(project_id: str, db: Session = Depends(get_db)) -> AnalysisReportResponse:
    get_project_or_404(db, project_id)
    stmt = (
        select(AnalysisReport)
        .where(AnalysisReport.project_id == project_id)
        .order_by(AnalysisReport.created_at.desc(), AnalysisReport.id.desc())
        .limit(1)
    )
    report = db.scalars(stmt).first()
    if report is None:
        raise AnalysisNotFoundError()
    return AnalysisReportResponse.from_report(report)


@router.get("", response_model=AnalysisListResponse)
def list_analysis(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> AnalysisListResponse:
    get_project_or_404(db, project_id)
    total = (
        db.scalar(
            select(func.count())
            .select_from(AnalysisReport)
            .where(AnalysisReport.project_id == project_id)
        )
        or 0
    )
    stmt = (
        select(AnalysisReport)
        .where(AnalysisReport.project_id == project_id)
        .order_by(AnalysisReport.created_at.desc(), AnalysisReport.id.desc())
        .limit(limit)
        .offset(offset)
    )
    reports = db.scalars(stmt).all()
    return AnalysisListResponse(
        items=[AnalysisReportResponse.from_report(r) for r in reports],
        total=int(total),
        limit=limit,
        offset=offset,
    )
