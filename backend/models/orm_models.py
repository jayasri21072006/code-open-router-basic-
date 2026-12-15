"""SQLAlchemy ORM models (ARCHITECTURE.md §10.2).

Portability rules (§10.1): UUIDs as ``CHAR(36)`` strings, timestamps as
timezone-aware UTC datetimes, JSON via SQLAlchemy ``JSON`` — no SQLite- or
PostgreSQL-only types, so switching ``DATABASE_URL`` to PostgreSQL later
needs no model changes.

Task 02 note: all v1 tables are declared now so later phases (parsing,
chat, generation) need no schema churn, but only ``projects`` and
``documents`` are exercised by Task 02 routes. The other tables are inert
persistence definitions until their owning phases land.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, relationship


def new_uuid() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "projects"

    id = Column(String(36), primary_key=True, default=new_uuid)
    title = Column(String(255), nullable=False)
    # Reserved for future accounts; always NULL in v1 (ADR-007).
    user_id = Column(String(64), nullable=True)
    # Aggregate pointers ("current" state). SET NULL if a target row is
    # deleted; the service layer also clears them explicitly.
    active_resume_document_id = Column(
        String(36), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True
    )
    active_jd_document_id = Column(
        String(36), ForeignKey("documents.id", ondelete="SET NULL"), nullable=True
    )
    current_resume_version_id = Column(
        String(36), ForeignKey("resume_versions.id", ondelete="SET NULL"), nullable=True
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    # foreign_keys is required: projects also points at documents via the
    # active_* pointer FKs, which would otherwise make this join ambiguous.
    documents = relationship(
        "Document",
        back_populates="project",
        cascade="all, delete-orphan",
        foreign_keys="[Document.project_id]",
    )


class Document(Base):
    __tablename__ = "documents"
    __table_args__ = (
        Index("ix_documents_project_kind_created", "project_id", "kind", "created_at"),
    )

    id = Column(String(36), primary_key=True, default=new_uuid)
    project_id = Column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind = Column(String(16), nullable=False)  # resume | jd
    source_type = Column(String(16), nullable=False)  # upload | text
    original_filename = Column(String(255), nullable=True)  # display metadata only
    # Relative server-generated path: uploads/<project_id>/<uuid>.<ext>; NULL for text JDs.
    stored_path = Column(String(512), nullable=True)
    media_type = Column(String(255), nullable=True)
    extension = Column(String(16), nullable=True)  # without dot, e.g. "pdf"
    size_bytes = Column(Integer, nullable=True)
    sha256 = Column(String(64), nullable=True)
    raw_text = Column(Text, nullable=True)  # JD text / resume plain-text cache (later phases)
    # ParsedJD snapshot (§5.2 core dict) for kind="jd" rows, so analysis does
    # not re-parse raw_text and results stay reproducible. Additive column
    # beyond §10.2's original field list (Task 02.6); NULL for resumes.
    parsed_jd_json = Column(JSON, nullable=True)
    warnings_json = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    project = relationship(
        "Project", back_populates="documents", foreign_keys="[Document.project_id]"
    )


class ResumeVersion(Base):
    __tablename__ = "resume_versions"
    __table_args__ = (
        Index("ix_resume_versions_project_created", "project_id", "created_at"),
    )

    id = Column(String(36), primary_key=True, default=new_uuid)
    project_id = Column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    source_document_id = Column(String(36), ForeignKey("documents.id"), nullable=False)
    base_version_id = Column(String(36), ForeignKey("resume_versions.id"), nullable=True)
    proposal_id = Column(String(36), nullable=True)  # chat proposal that produced this version
    created_by = Column(String(16), nullable=False)  # upload | edit_apply
    source_format = Column(String(8), nullable=False)  # pdf | docx
    is_reconstructed = Column(Boolean, nullable=False, default=False)
    # Internal object incl. layout metadata (§5.1); stripped to the public
    # view at the schema layer — never serialised directly.
    parsed_resume_json = Column(JSON, nullable=False)
    plain_text = Column(Text, nullable=True)
    edit_plan_json = Column(JSON, nullable=True)
    # Working DOCX for this version (relative, generated/<pid>/versions/<id>.docx);
    # NULL for upload versions, whose working copy is the stored original (§9.6).
    working_path = Column(String(512), nullable=True)
    version_number = Column(Integer, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("project_id", "client_message_id", name="uq_messages_project_client_msg"),
        Index("ix_messages_project_seq", "project_id", "seq"),
    )

    id = Column(String(36), primary_key=True, default=new_uuid)
    seq = Column(Integer, nullable=False)  # monotonic per project
    project_id = Column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    role = Column(String(16), nullable=False)  # user | assistant
    content = Column(Text, nullable=False)
    client_message_id = Column(String(36), nullable=True)  # idempotency key (§9.5)
    intent = Column(String(32), nullable=True)
    proposal_id = Column(String(36), nullable=True)
    proposal_status = Column(String(16), nullable=True)  # proposed|applied|rejected|invalid
    base_resume_version_id = Column(String(36), nullable=True)
    resulting_resume_version_id = Column(String(36), nullable=True)
    edit_plan_json = Column(JSON, nullable=True)
    guardrail_issues_json = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class AnalysisReport(Base):
    __tablename__ = "analysis_reports"
    __table_args__ = (
        Index("ix_analysis_reports_project_created", "project_id", "created_at"),
    )

    id = Column(String(36), primary_key=True, default=new_uuid)
    project_id = Column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    resume_version_id = Column(String(36), ForeignKey("resume_versions.id"), nullable=False)
    jd_document_id = Column(String(36), ForeignKey("documents.id"), nullable=False)
    compatibility_score = Column(Float, nullable=True)
    report_json = Column(JSON, nullable=False)  # full AnalysisReportResponse body (§9.4)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class GenerationAttempt(Base):
    __tablename__ = "generation_attempts"

    id = Column(String(36), primary_key=True, default=new_uuid)
    project_id = Column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    resume_version_id = Column(String(36), ForeignKey("resume_versions.id"), nullable=False)
    status = Column(String(16), nullable=False)  # succeeded | needs_input | failed
    allow_unverified = Column(Boolean, nullable=False, default=False)
    result_json = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class GeneratedFile(Base):
    __tablename__ = "generated_files"

    id = Column(String(36), primary_key=True, default=new_uuid)
    project_id = Column(
        String(36), ForeignKey("projects.id", ondelete="CASCADE"), nullable=False, index=True
    )
    generation_id = Column(String(36), ForeignKey("generation_attempts.id"), nullable=False)
    resume_version_id = Column(String(36), ForeignKey("resume_versions.id"), nullable=False)
    format = Column(String(8), nullable=False)  # pdf | docx
    stored_path = Column(String(512), nullable=False)  # generated/<project_id>/<uuid>.<ext>
    size_bytes = Column(Integer, nullable=False)
    sha256 = Column(String(64), nullable=False)
    page_count = Column(Integer, nullable=True)  # NULL ⇒ unverified
    validation_status = Column(String(16), nullable=False)  # passed|unverified|failed
    validation_details_json = Column(JSON, nullable=True)
    # Raw tokens never stored — only SHA-256 hash + expiry, and only when
    # issued (succeeded outcomes, §9.6). NULL on needs_input rows.
    download_token_hash = Column(String(64), nullable=True)
    token_expires_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
