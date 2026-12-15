"""Project endpoints (§9.2 #2–#6): create, list, get, rename, delete.

Thin handlers: validate → ORM via session → typed DTO. Project deletion
removes DB rows (cascade) and the project's storage folders together
(§10.3); DB commit happens first, then best-effort file cleanup is logged
server-side if it fails.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from backend.models.database import get_db
from backend.models.orm_models import (
    AnalysisReport,
    Document,
    GeneratedFile,
    GenerationAttempt,
    Message,
    Project,
    ResumeVersion,
)
from backend.models.schemas import (
    ProjectCreate,
    ProjectListResponse,
    ProjectPatch,
    ProjectResponse,
)
from backend.utils.errors import AppValidationError, ProjectNotFoundError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects", tags=["projects"])

DEFAULT_TITLE = "Untitled project"


def cleaned_title(title: str | None) -> str | None:
    """Strip whitespace; ``None`` when absent/blank (callers decide policy)."""
    if title is None:
        return None
    stripped = title.strip()
    return stripped or None


def get_project_or_404(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise ProjectNotFoundError()
    return project


@router.post("", response_model=ProjectResponse, status_code=201)
def create_project(payload: ProjectCreate, db: Session = Depends(get_db)) -> ProjectResponse:
    project = Project(title=cleaned_title(payload.title) or DEFAULT_TITLE)
    db.add(project)
    db.commit()
    db.refresh(project)
    return ProjectResponse.from_project(project)


@router.get("", response_model=ProjectListResponse)
def list_projects(
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> ProjectListResponse:
    total = db.scalar(select(func.count()).select_from(Project)) or 0
    # Most recently touched first (dashboard "recent projects").
    stmt = (
        select(Project)
        .order_by(Project.updated_at.desc(), Project.created_at.desc(), Project.id.desc())
        .limit(limit)
        .offset(offset)
    )
    projects = db.scalars(stmt).all()
    return ProjectListResponse(
        items=[ProjectResponse.from_project(p) for p in projects],
        total=int(total),
        limit=limit,
        offset=offset,
    )


@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(project_id: str, db: Session = Depends(get_db)) -> ProjectResponse:
    return ProjectResponse.from_project(get_project_or_404(db, project_id))


@router.patch("/{project_id}", response_model=ProjectResponse)
def rename_project(
    project_id: str, payload: ProjectPatch, db: Session = Depends(get_db)
) -> ProjectResponse:
    project = get_project_or_404(db, project_id)
    if payload.title is not None:
        title = cleaned_title(payload.title)
        if title is None:
            raise AppValidationError("Project title cannot be blank.")
        project.title = title
        db.commit()
        db.refresh(project)
    return ProjectResponse.from_project(project)


@router.delete("/{project_id}", status_code=204)
def delete_project(
    project_id: str, request: Request, db: Session = Depends(get_db)
) -> Response:
    project = get_project_or_404(db, project_id)
    # Delete children in FK-safe order explicitly: plain FKs from
    # analysis/generated rows to documents/versions would otherwise
    # violate constraints before the project_id cascades run (§10.3
    # still removes the folders below).
    for model in (GeneratedFile, AnalysisReport, Message, GenerationAttempt):
        db.execute(delete(model).where(model.project_id == project_id))
    db.execute(
        update(ResumeVersion)
        .where(ResumeVersion.project_id == project_id)
        .values(base_version_id=None)
    )
    db.execute(delete(ResumeVersion).where(ResumeVersion.project_id == project_id))
    db.execute(delete(Document).where(Document.project_id == project_id))
    db.delete(project)
    db.commit()
    # Files live outside the DB transaction; remove both project folders.
    try:
        request.app.state.file_storage.remove_project_files(project_id)
    except Exception:  # never fail the request after a successful row delete
        logger.warning("Project %s rows deleted but file cleanup failed.", project_id, exc_info=True)
    return Response(status_code=204)
