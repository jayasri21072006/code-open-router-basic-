"""Current resume + version history endpoints (§9.2 #13, #14, #15).

All responses use the public ParsedResumeResponse (layout stripped). The
current version is whatever ``projects.current_resume_version_id`` points
to (§9.4); history stays readable by version id (§9.2 #15).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.models.database import get_db
from backend.models.orm_models import ResumeVersion
from backend.models.schemas import (
    ParsedResumeResponse,
    ResumeVersionListResponse,
    ResumeVersionSummary,
)
from backend.routes.projects import get_project_or_404
from backend.utils.errors import ResumeRequiredError, ResumeVersionNotFoundError

router = APIRouter(prefix="/projects/{project_id}/resume", tags=["resume"])


def _get_version_or_404(db: Session, project_id: str, version_id: str) -> ResumeVersion:
    """Scoped lookup: a version from another project is a 404 (§9.7)."""
    version = db.get(ResumeVersion, version_id)
    if version is None or version.project_id != project_id:
        raise ResumeVersionNotFoundError()
    return version


@router.get("", response_model=ParsedResumeResponse)
def get_current_resume(project_id: str, db: Session = Depends(get_db)) -> ParsedResumeResponse:
    project = get_project_or_404(db, project_id)
    if not project.current_resume_version_id:
        raise ResumeRequiredError()
    version = _get_version_or_404(db, project_id, project.current_resume_version_id)
    return ParsedResumeResponse.from_version(version)


@router.get("/versions", response_model=ResumeVersionListResponse)
def list_resume_versions(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> ResumeVersionListResponse:
    get_project_or_404(db, project_id)
    total = (
        db.scalar(
            select(func.count())
            .select_from(ResumeVersion)
            .where(ResumeVersion.project_id == project_id)
        )
        or 0
    )
    stmt = (
        select(ResumeVersion)
        .where(ResumeVersion.project_id == project_id)
        .order_by(
            ResumeVersion.version_number.desc(),
            ResumeVersion.created_at.desc(),
            ResumeVersion.id.desc(),
        )
        .limit(limit)
        .offset(offset)
    )
    versions = db.scalars(stmt).all()
    return ResumeVersionListResponse(
        items=[ResumeVersionSummary.from_version(v) for v in versions],
        total=int(total),
        limit=limit,
        offset=offset,
    )


@router.get("/versions/{version_id}", response_model=ParsedResumeResponse)
def get_resume_version(
    project_id: str, version_id: str, db: Session = Depends(get_db)
) -> ParsedResumeResponse:
    get_project_or_404(db, project_id)
    version = _get_version_or_404(db, project_id, version_id)
    return ParsedResumeResponse.from_version(version)
