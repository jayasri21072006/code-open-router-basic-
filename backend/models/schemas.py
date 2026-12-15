"""Public API DTOs (ARCHITECTURE.md §9) — snake_case wire names throughout.

These models are the contract the frontend/Android clients mirror. Internal
storage details never appear here: no ``stored_path``, no ``sha256``, no
layout metadata (§9.1). ORM objects are mapped explicitly via the
``from_*`` classmethods; ORM instances are never serialised directly.

Task 02 scope: health, project create/get/list/patch, and document upload /
list responses. Task 02.6 adds the §9.4 ParsedResume/ParsedJD/analysis DTOs
(now that Tasks 03–05 parsers/analyzer exist). Chat/generation DTOs belong
to Tasks 06–08 and are added here when those land.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator

T = TypeVar("T")


def to_iso_z(value: datetime) -> str:
    """Format a datetime as ISO-8601 UTC with a ``Z`` suffix (§9.1).

    SQLite round-trips timezone-aware values as naive UTC, so naive values
    are treated as UTC.
    """
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


class _BaseSchema(BaseModel):
    model_config = ConfigDict(extra="ignore")  # unknown fields ignored (§9.1)


# --- Health --------------------------------------------------------------------


class HealthResponse(_BaseSchema):
    status: str
    version: str
    gemini_configured: bool
    libreoffice_available: bool


# --- Shared --------------------------------------------------------------------


class Warning(_BaseSchema):
    code: str
    message: str


class PaginatedResponse(_BaseSchema, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


# --- Projects ------------------------------------------------------------------


class ProjectCreate(_BaseSchema):
    title: str | None = Field(default=None, max_length=255)


class ProjectPatch(_BaseSchema):
    title: str | None = Field(default=None, max_length=255)


class ProjectResponse(_BaseSchema):
    id: str
    title: str
    user_id: str | None = None
    active_resume_document_id: str | None = None
    active_jd_document_id: str | None = None
    current_resume_version_id: str | None = None
    created_at: datetime
    updated_at: datetime

    @field_serializer("created_at", "updated_at", when_used="json")
    def _serialize_timestamps(self, value: datetime) -> str:
        return to_iso_z(value)

    @classmethod
    def from_project(cls, project) -> "ProjectResponse":  # noqa: ANN001 - ORM type
        return cls(
            id=project.id,
            title=project.title,
            user_id=project.user_id,
            active_resume_document_id=project.active_resume_document_id,
            active_jd_document_id=project.active_jd_document_id,
            current_resume_version_id=project.current_resume_version_id,
            created_at=project.created_at,
            updated_at=project.updated_at,
        )


class ProjectListResponse(PaginatedResponse[ProjectResponse]):
    pass


# --- Documents -----------------------------------------------------------------


class DocumentResponse(_BaseSchema):
    """Public document metadata (§9.4). Never contains ``stored_path``."""

    id: str
    project_id: str
    kind: str  # resume | jd
    source_type: str  # upload | text
    original_filename: str | None = None
    media_type: str | None = None
    extension: str | None = None
    size_bytes: int | None = None
    warnings: list[Warning] = Field(default_factory=list)
    created_at: datetime

    @field_serializer("created_at", when_used="json")
    def _serialize_created_at(self, value: datetime) -> str:
        return to_iso_z(value)

    @classmethod
    def from_document(cls, document) -> "DocumentResponse":  # noqa: ANN001 - ORM type
        raw_warnings = document.warnings_json or []
        warnings = [
            w if isinstance(w, Warning) else Warning(**w)
            for w in raw_warnings
            if isinstance(w, (Warning, dict))
        ]
        return cls(
            id=document.id,
            project_id=document.project_id,
            kind=document.kind,
            source_type=document.source_type,
            original_filename=document.original_filename,
            media_type=document.media_type,
            extension=document.extension,
            size_bytes=document.size_bytes,
            warnings=warnings,
            created_at=document.created_at,
        )


class DocumentListResponse(PaginatedResponse[DocumentResponse]):
    pass


def _warnings_from_raw(raw: Any) -> list[Warning]:
    warnings: list[Warning] = []
    for item in raw or []:
        if isinstance(item, Warning):
            warnings.append(item)
        elif isinstance(item, dict) and "code" in item:
            warnings.append(Warning(code=str(item["code"]), message=str(item.get("message", ""))))
    return warnings


def _str_list(value: Any) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    return [item if isinstance(item, str) else str(item) for item in value]


def _entry_dicts(value: Any) -> list[dict]:
    if not isinstance(value, (list, tuple)):
        return []
    return [item for item in value if isinstance(item, dict)]


# --- ParsedResume (public view, §9.4) -------------------------------------------
# Internal layout metadata (top-level ``layout`` and per-section ``layout`` in
# the stored parsed_resume_json) is stripped here, field by field.


class PersonalInfo(_BaseSchema):
    full_name: str | None = None
    email: str | None = None
    phone: str | None = None
    location: str | None = None
    links: list[str] = Field(default_factory=list)


class SkillGroup(_BaseSchema):
    category: str | None = None
    items: list[str] = Field(default_factory=list)


class EducationEntry(_BaseSchema):
    institution: str | None = None
    degree: str | None = None
    field: str | None = None
    dates: str | None = None
    description: str | None = None


class ExperienceEntry(_BaseSchema):
    job_title: str | None = None
    company: str | None = None
    dates: str | None = None
    location: str | None = None
    bullets: list[str] = Field(default_factory=list)


class ProjectEntry(_BaseSchema):
    name: str | None = None
    description: str | None = None
    technologies: list[str] = Field(default_factory=list)
    links: list[str] = Field(default_factory=list)
    bullets: list[str] = Field(default_factory=list)


class CertificationEntry(_BaseSchema):
    name: str = ""
    issuer: str | None = None
    year_or_dates: str | None = None


class AchievementEntry(_BaseSchema):
    title: str = ""
    description: str | None = None


class PublicationEntry(_BaseSchema):
    title: str = ""
    venue: str | None = None
    year_or_dates: str | None = None


class PublicResumeSection(_BaseSchema):
    """One ordered text block (§9.4). Deliberately has NO ``layout`` field."""

    section_id: str
    section_type: str
    heading: str | None = None
    text: str = ""


class ParsedResumeResponse(_BaseSchema):
    id: str  # resume version id
    project_id: str
    source_document_id: str
    source_format: str  # pdf | docx
    is_reconstructed: bool = False
    version_number: int
    created_by: str  # upload | edit_apply
    personal_info: PersonalInfo = Field(default_factory=PersonalInfo)
    summary: str | None = None
    skills: list[SkillGroup] = Field(default_factory=list)
    education: list[EducationEntry] = Field(default_factory=list)
    experience: list[ExperienceEntry] = Field(default_factory=list)
    internships: list[ExperienceEntry] = Field(default_factory=list)
    projects: list[ProjectEntry] = Field(default_factory=list)
    certifications: list[CertificationEntry] = Field(default_factory=list)
    achievements: list[AchievementEntry] = Field(default_factory=list)
    publications: list[PublicationEntry] = Field(default_factory=list)
    sections: list[PublicResumeSection] = Field(default_factory=list)
    warnings: list[Warning] = Field(default_factory=list)
    created_at: datetime

    @field_serializer("created_at", when_used="json")
    def _serialize_created_at(self, value: datetime) -> str:
        return to_iso_z(value)

    @classmethod
    def from_version(cls, version) -> "ParsedResumeResponse":  # noqa: ANN001 - ORM type
        parsed = version.parsed_resume_json if isinstance(version.parsed_resume_json, dict) else {}
        personal = parsed.get("personal_info") if isinstance(parsed.get("personal_info"), dict) else {}
        return cls(
            id=version.id,
            project_id=version.project_id,
            source_document_id=version.source_document_id,
            source_format=version.source_format,
            is_reconstructed=bool(version.is_reconstructed),
            version_number=int(version.version_number),
            created_by=version.created_by,
            personal_info=PersonalInfo(
                full_name=personal.get("full_name"),
                email=personal.get("email"),
                phone=personal.get("phone"),
                location=personal.get("location"),
                links=_str_list(personal.get("links")),
            ),
            summary=parsed.get("summary"),
            skills=[
                SkillGroup(category=s.get("category"), items=_str_list(s.get("items")))
                for s in _entry_dicts(parsed.get("skills"))
            ],
            education=[
                EducationEntry(
                    institution=e.get("institution"),
                    degree=e.get("degree"),
                    field=e.get("field"),
                    dates=e.get("dates"),
                    description=e.get("description"),
                )
                for e in _entry_dicts(parsed.get("education"))
            ],
            experience=[
                ExperienceEntry(
                    job_title=e.get("job_title"),
                    company=e.get("company"),
                    dates=e.get("dates"),
                    location=e.get("location"),
                    bullets=_str_list(e.get("bullets")),
                )
                for e in _entry_dicts(parsed.get("experience"))
            ],
            internships=[
                ExperienceEntry(
                    job_title=e.get("job_title"),
                    company=e.get("company"),
                    dates=e.get("dates"),
                    location=e.get("location"),
                    bullets=_str_list(e.get("bullets")),
                )
                for e in _entry_dicts(parsed.get("internships"))
            ],
            projects=[
                ProjectEntry(
                    name=p.get("name"),
                    description=p.get("description"),
                    technologies=_str_list(p.get("technologies")),
                    links=_str_list(p.get("links")),
                    bullets=_str_list(p.get("bullets")),
                )
                for p in _entry_dicts(parsed.get("projects"))
            ],
            certifications=[
                CertificationEntry(
                    name=p.get("name") or "",
                    issuer=p.get("issuer"),
                    year_or_dates=p.get("year_or_dates"),
                )
                for p in _entry_dicts(parsed.get("certifications"))
            ],
            achievements=[
                AchievementEntry(title=p.get("title") or "", description=p.get("description"))
                for p in _entry_dicts(parsed.get("achievements"))
            ],
            publications=[
                PublicationEntry(
                    title=p.get("title") or "",
                    venue=p.get("venue"),
                    year_or_dates=p.get("year_or_dates"),
                )
                for p in _entry_dicts(parsed.get("publications"))
            ],
            sections=[
                PublicResumeSection(
                    section_id=str(s.get("section_id") or ""),
                    section_type=str(s.get("section_type") or "other"),
                    heading=s.get("heading"),
                    text=s.get("text") or "",
                )
                for s in _entry_dicts(parsed.get("sections"))
            ],
            warnings=_warnings_from_raw(parsed.get("warnings")),
            created_at=version.created_at,
        )


class ResumeUploadResponse(_BaseSchema):
    """§9.4 wrapper for POST …/documents/resume."""

    document: DocumentResponse
    resume: ParsedResumeResponse
    warnings: list[Warning] = Field(default_factory=list)


class ResumeVersionSummary(_BaseSchema):
    """Minimal history entry for GET …/resume/versions (§9.2 #14)."""

    id: str
    project_id: str
    source_document_id: str
    base_version_id: str | None = None
    proposal_id: str | None = None
    created_by: str
    source_format: str
    is_reconstructed: bool = False
    version_number: int
    created_at: datetime

    @field_serializer("created_at", when_used="json")
    def _serialize_created_at(self, value: datetime) -> str:
        return to_iso_z(value)

    @classmethod
    def from_version(cls, version) -> "ResumeVersionSummary":  # noqa: ANN001 - ORM type
        return cls(
            id=version.id,
            project_id=version.project_id,
            source_document_id=version.source_document_id,
            base_version_id=version.base_version_id,
            proposal_id=version.proposal_id,
            created_by=version.created_by,
            source_format=version.source_format,
            is_reconstructed=bool(version.is_reconstructed),
            version_number=int(version.version_number),
            created_at=version.created_at,
        )


class ResumeVersionListResponse(PaginatedResponse[ResumeVersionSummary]):
    pass


# --- ParsedJD (§9.4) --------------------------------------------------------------


class JdTextCreate(_BaseSchema):
    """POST …/jd/text body. Locked field is ``raw_text``; ``text`` accepted
    as an additive alias (populate_by_name) — responses always use raw_text."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    title: str | None = Field(default=None, max_length=255)
    raw_text: str = Field(min_length=1, max_length=200_000)

    @model_validator(mode="before")
    @classmethod
    def _accept_text_alias(cls, data: object) -> object:
        # Additive ``text`` alias for raw_text WITHOUT validation_alias
        # metadata: FastAPI 0.115.6 re-applies model FieldInfo through a
        # standalone TypeAdapter, where pydantic 2.14 warns that
        # validation_alias is ineffective (UnsupportedFieldAttributeWarning)
        # for BOTH the bare-Field and Annotated forms. A pre-validator
        # carries no alias metadata, so both keys bind warning-free;
        # serialization always uses ``raw_text``.
        if isinstance(data, dict) and "raw_text" not in data and "text" in data:
            data = {**data, "raw_text": data["text"]}
        return data


class ParsedJDResponse(_BaseSchema):
    id: str  # document id
    project_id: str
    title: str | None = None
    raw_text: str = ""
    required_skills: list[str] = Field(default_factory=list)
    preferred_skills: list[str] = Field(default_factory=list)
    experience_requirements: str | None = None
    responsibilities: list[str] = Field(default_factory=list)
    qualifications: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    warnings: list[Warning] = Field(default_factory=list)
    created_at: datetime

    @field_serializer("created_at", when_used="json")
    def _serialize_created_at(self, value: datetime) -> str:
        return to_iso_z(value)

    @classmethod
    def from_document(cls, document, parsed_jd: dict) -> "ParsedJDResponse":  # noqa: ANN001
        parsed = parsed_jd if isinstance(parsed_jd, dict) else {}
        return cls(
            id=document.id,
            project_id=document.project_id,
            title=parsed.get("title"),
            raw_text=parsed.get("raw_text") or document.raw_text or "",
            required_skills=_str_list(parsed.get("required_skills")),
            preferred_skills=_str_list(parsed.get("preferred_skills")),
            experience_requirements=parsed.get("experience_requirements"),
            responsibilities=_str_list(parsed.get("responsibilities")),
            qualifications=_str_list(parsed.get("qualifications")),
            keywords=_str_list(parsed.get("keywords")),
            warnings=_warnings_from_raw(
                parsed.get("warnings") if parsed.get("warnings") else document.warnings_json
            ),
            created_at=document.created_at,
        )


class JdCreateResponse(_BaseSchema):
    """§9.4 wrapper for POST …/documents/jd and POST …/jd/text.

    For text JDs ``document`` is the text-sourced documents row
    (``source_type="text"``, no stored file) per §9.4 — never null.
    """

    document: DocumentResponse
    jd: ParsedJDResponse
    warnings: list[Warning] = Field(default_factory=list)


# --- Analysis (§9.4) ----------------------------------------------------------------


class AnalysisCreate(_BaseSchema):
    jd_document_id: str | None = None


class ScoreBreakdownEntry(_BaseSchema):
    component: str  # required_skills|preferred_skills|keywords|experience_signal
    points: float
    max_points: float
    explanation: str = ""


class MatchedSkill(_BaseSchema):
    skill: str
    requirement: str  # required | preferred
    sections: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)


class MissingSkill(_BaseSchema):
    skill: str
    requirement: str  # required | preferred


class AnalysisSuggestion(_BaseSchema):
    category: str
    message: str
    related_skills: list[str] = Field(default_factory=list)


class AnalysisReportResponse(_BaseSchema):
    id: str
    project_id: str
    resume_version_id: str
    jd_document_id: str
    compatibility_score: float
    score_breakdown: list[ScoreBreakdownEntry] = Field(default_factory=list)
    # Detailed objects per resume_analyzer integration notes (§9.4 leaves the
    # element shape open; the analyzer's MatchedSkill/MissingSkill are the
    # contract). The plain string lists below are additive views (§9.1).
    matched_skills: list[MatchedSkill] = Field(default_factory=list)
    missing_skills: list[MissingSkill] = Field(default_factory=list)
    matched_required_skills: list[str] = Field(default_factory=list)
    matched_preferred_skills: list[str] = Field(default_factory=list)
    missing_required_skills: list[str] = Field(default_factory=list)
    missing_preferred_skills: list[str] = Field(default_factory=list)
    relevant_projects: list[str] = Field(default_factory=list)
    relevant_project_details: list[dict[str, Any]] = Field(default_factory=list)
    relevant_experience: list[str] = Field(default_factory=list)
    relevant_experience_details: list[dict[str, Any]] = Field(default_factory=list)
    suggestions: list[AnalysisSuggestion] = Field(default_factory=list)
    is_official_ats_score: bool = False
    created_at: datetime

    @field_serializer("created_at", when_used="json")
    def _serialize_created_at(self, value: datetime) -> str:
        return to_iso_z(value)

    @classmethod
    def from_report(cls, report) -> "AnalysisReportResponse":  # noqa: ANN001 - ORM type
        body = report.report_json if isinstance(report.report_json, dict) else {}
        score = report.compatibility_score
        if score is None:
            score = body.get("compatibility_score", 0.0)
        return cls(
            id=report.id,
            project_id=report.project_id,
            resume_version_id=report.resume_version_id,
            jd_document_id=report.jd_document_id,
            compatibility_score=float(score),
            score_breakdown=[
                ScoreBreakdownEntry(
                    component=str(e.get("component") or ""),
                    points=float(e.get("points") or 0.0),
                    max_points=float(e.get("max_points") or 0.0),
                    explanation=str(e.get("explanation") or ""),
                )
                for e in _entry_dicts(body.get("score_breakdown"))
            ],
            matched_skills=[
                MatchedSkill(
                    skill=str(m.get("skill") or ""),
                    requirement=str(m.get("requirement") or "required"),
                    sections=_str_list(m.get("sections")),
                    evidence=_str_list(m.get("evidence")),
                )
                for m in _entry_dicts(body.get("matched_skills"))
            ],
            missing_skills=[
                MissingSkill(
                    skill=str(m.get("skill") or ""),
                    requirement=str(m.get("requirement") or "required"),
                )
                for m in _entry_dicts(body.get("missing_skills"))
            ],
            matched_required_skills=_str_list(body.get("matched_required_skills")),
            matched_preferred_skills=_str_list(body.get("matched_preferred_skills")),
            missing_required_skills=_str_list(body.get("missing_required_skills")),
            missing_preferred_skills=_str_list(body.get("missing_preferred_skills")),
            relevant_projects=_str_list(body.get("relevant_projects")),
            relevant_project_details=[
                d for d in (body.get("relevant_project_details") or []) if isinstance(d, dict)
            ],
            relevant_experience=_str_list(body.get("relevant_experience")),
            relevant_experience_details=[
                d for d in (body.get("relevant_experience_details") or []) if isinstance(d, dict)
            ],
            suggestions=[
                AnalysisSuggestion(
                    category=str(s.get("category") or ""),
                    message=str(s.get("message") or ""),
                    related_skills=_str_list(s.get("related_skills")),
                )
                for s in _entry_dicts(body.get("suggestions"))
            ],
            is_official_ats_score=bool(body.get("is_official_ats_score", False)),
            created_at=report.created_at,
        )


class AnalysisListResponse(PaginatedResponse[AnalysisReportResponse]):
    pass


# --- Edit proposals: apply / reject (§9.5, Task 02.7) ------------------------------


class ApplyProposalRequest(_BaseSchema):
    edit_ids: list[str] | None = None


class ApplyEditResult(_BaseSchema):
    """Per-edit outcome (additive detail beyond §9.5's id lists)."""

    edit_id: str
    applied: bool
    code: str | None = None
    reason: str | None = None
    section_id: str | None = None
    section_type: str | None = None
    action: str | None = None


class ApplyProposalResponse(_BaseSchema):
    """§9.5 apply outcome. ``new_resume_version`` is null only in the
    zero-applied case (200, no version created — see routes/edit_plans.py)."""

    new_resume_version: ParsedResumeResponse | None = None
    applied_edit_ids: list[str] = Field(default_factory=list)
    skipped_edit_ids: list[str] = Field(default_factory=list)
    edit_results: list[ApplyEditResult] = Field(default_factory=list)
    warnings: list[Warning] = Field(default_factory=list)


class RejectProposalResponse(_BaseSchema):
    proposal_id: str
    status: str = "rejected"


# --- Generation / generated files (§9.6, Task 02.7) ---------------------------------


class GenerationCreate(_BaseSchema):
    resume_version_id: str | None = None
    allow_unverified: bool = False


class GeneratedFileResponse(_BaseSchema):
    """Public generated-file shape (§9.6). Never carries internal paths.
    URLs are populated only in the POST /generation response at issuance
    (raw tokens are never stored, so list/get always return null URLs)."""

    id: str
    format: str  # pdf | docx
    media_type: str
    size_bytes: int
    page_count: int | None = None
    validation_status: str  # passed | unverified
    download_url: str | None = None
    preview_url: str | None = None
    expires_at: datetime | None = None

    @field_serializer("expires_at", when_used="json")
    def _serialize_expires_at(self, value: datetime | None) -> str | None:
        return to_iso_z(value) if value is not None else None

    @classmethod
    def from_generated_file(
        cls,
        generated_file,  # noqa: ANN001 - ORM type
        *,
        raw_token: str | None = None,
    ) -> "GeneratedFileResponse":
        media_types = {
            "pdf": "application/pdf",
            "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        }
        download_url = None
        preview_url = None
        base = (
            f"/api/v1/projects/{generated_file.project_id}"
            f"/generated-files/{generated_file.id}"
        )
        if raw_token:
            download_url = f"{base}/download?token={raw_token}"
            if generated_file.format == "pdf":
                preview_url = f"{base}/preview?token={raw_token}"
        return cls(
            id=generated_file.id,
            format=generated_file.format,
            media_type=media_types.get(generated_file.format, "application/octet-stream"),
            size_bytes=int(generated_file.size_bytes),
            page_count=generated_file.page_count,
            validation_status=generated_file.validation_status,
            download_url=download_url,
            preview_url=preview_url,
            expires_at=generated_file.token_expires_at,
        )


class GeneratedFileListResponse(PaginatedResponse[GeneratedFileResponse]):
    pass


class OverflowSection(_BaseSchema):
    section_type: str | None = None
    heading: str | None = None
    word_count: int = 0


class GenerationOverflow(_BaseSchema):
    message: str
    longest_sections: list[OverflowSection] = Field(default_factory=list)


class GenerationResponse(_BaseSchema):
    id: str  # generation attempt id
    project_id: str
    resume_version_id: str
    status: str  # succeeded | needs_input
    validation_status: str  # passed | unverified | failed
    required_user_action: str | None = None
    files: list[GeneratedFileResponse] = Field(default_factory=list)
    overflow: GenerationOverflow | None = None
    warnings: list[Warning] = Field(default_factory=list)
    created_at: datetime

    @field_serializer("created_at", when_used="json")
    def _serialize_created_at(self, value: datetime) -> str:
        return to_iso_z(value)


# --- Chat (§9.5, Task 02.8) ---------------------------------------------------------


class ChatMessageCreate(_BaseSchema):
    content: str = Field(min_length=1, max_length=8000)
    client_message_id: str | None = None


class MessageResponse(_BaseSchema):
    id: str
    project_id: str
    role: str  # user | assistant
    content: str
    intent: str | None = None
    proposal_id: str | None = None
    proposal_status: str | None = None
    base_resume_version_id: str | None = None
    resulting_resume_version_id: str | None = None
    created_at: datetime

    @field_serializer("created_at", when_used="json")
    def _serialize_created_at(self, value: datetime) -> str:
        return to_iso_z(value)

    @classmethod
    def from_message(cls, message) -> "MessageResponse":  # noqa: ANN001 - ORM type
        return cls(
            id=message.id,
            project_id=message.project_id,
            role=message.role,
            content=message.content,
            intent=message.intent,
            proposal_id=message.proposal_id,
            proposal_status=message.proposal_status,
            base_resume_version_id=message.base_resume_version_id,
            resulting_resume_version_id=message.resulting_resume_version_id,
            created_at=message.created_at,
        )


class ChatHistoryResponse(PaginatedResponse[MessageResponse]):
    pass


class GuardrailIssueResponse(_BaseSchema):
    code: str
    message: str
    edit_id: str | None = None
    edit_index: int | None = None  # additive: position in the model's raw proposal


class EditGuardrailResponse(_BaseSchema):
    passed: bool
    issues: list[GuardrailIssueResponse] = Field(default_factory=list)


class EditPlanEditResponse(_BaseSchema):
    edit_id: str
    section_id: str | None = None
    section_type: str
    action: str  # replace | append | reorder_emphasis
    new_text: str = ""
    rationale: str = ""
    facts_used: list[str] = Field(default_factory=list)


class EditProposalResponse(_BaseSchema):
    proposal_id: str
    base_resume_version_id: str
    status: str
    summary: str = ""
    edits: list[EditPlanEditResponse] = Field(default_factory=list)
    guardrail: EditGuardrailResponse
    created_at: datetime

    @field_serializer("created_at", when_used="json")
    def _serialize_created_at(self, value: datetime) -> str:
        return to_iso_z(value)


class ChatTurnResponse(_BaseSchema):
    user_message: MessageResponse
    assistant_message: MessageResponse
    proposal: EditProposalResponse | None = None


# --- Edit proposal detail (additive GET, Task 10.1) -------------------------------


class EditProposalDetailEdit(_BaseSchema):
    """One persisted proposal edit. ``section`` is the Task 06 stored key
    (section_id or section name); ``section_id`` mirrors it for consumers
    built on the §9.5 EditPlanEdit shape."""

    edit_id: str
    section: str | None = None
    section_id: str | None = None
    section_type: str = ""
    action: str
    new_text: str = ""
    rationale: str = ""
    facts_used: list[str] = Field(default_factory=list)


class EditProposalDetailResponse(_BaseSchema):
    """GET …/chat/edit-plans/{proposal_id} (additive beyond locked §9)."""

    proposal_id: str
    status: str
    base_resume_version_id: str | None = None
    resulting_resume_version_id: str | None = None
    intent: str | None = None
    edits: list[EditProposalDetailEdit] = Field(default_factory=list)
    guardrail: EditGuardrailResponse
    created_at: datetime

    @field_serializer("created_at", when_used="json")
    def _serialize_created_at(self, value: datetime) -> str:
        return to_iso_z(value)
