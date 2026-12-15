"""Edit-proposal apply/reject endpoints (§9.2 #21, #22; §9.5).

Proposals are resolved from the persisted assistant message row
(``messages.proposal_id`` + ``edit_plan_json``, written by the Task 06 chat
route). Stored plan shapes accepted: the §9.5 proposal dict
(``{edits:[…], guardrail:{…}, base_resume_version_id}``), a bare edits list,
and Task 06 agent items (``section`` key, no ``edit_id`` — synthesized here
as ``edit-1…``). The Task 07 DocxEditor consumes all of these.

Decisions where §9.5 is silent (documented per Task 02.7):
* Zero applied edits → **200** with results and ``new_resume_version: null``;
  no version row, no pointer flip, working copy discarded, proposal stays
  ``proposed`` so the user can retry/reject. (≥1 applied → 201 + new version.)
* A stored guardrail with ``passed=false`` where **every** persisted edit
  fails → proposal marked ``invalid``, 409. A proposed *subset* with
  recorded rejected items (Task 02.8 reconciliation) stays applyable;
  individually failing edits are skipped per-edit below.
* Rejecting an ``invalid``/``proposed`` proposal → 200 ``rejected``;
  rejecting ``applied`` → 409; rejecting ``rejected`` → idempotent 200.
* Unknown requested ``edit_ids`` → per-item skip ``unknown_edit_id``.
* ``created_by`` is ``edit_apply`` per locked §10.2/§9.5 (not "user_apply").
"""

from __future__ import annotations

import logging
import uuid
from pathlib import Path

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.document_engine.docx_editor import DocxEditor, EditApplicationError
from backend.document_engine.layout_preserver import ResumeParseError
from backend.models.database import get_db
from backend.models.orm_models import Document, Message, ResumeVersion
from backend.models.schemas import (
    ApplyEditResult,
    ApplyProposalRequest,
    ApplyProposalResponse,
    EditGuardrailResponse,
    EditProposalDetailEdit,
    EditProposalDetailResponse,
    GuardrailIssueResponse,
    ParsedResumeResponse,
    RejectProposalResponse,
    Warning,
)
from backend.routes.documents import map_parse_error
from backend.routes.projects import get_project_or_404
from backend.services.resume_parser import parse_resume
from backend.utils.errors import (
    InternalError,
    ProposalNotApplicableError,
    ProposalNotFoundError,
    StaleResumeVersionError,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects/{project_id}/chat/edit-plans", tags=["edit-plans"])


def _resolve_proposal(db: Session, project_id: str, proposal_id: str) -> Message:
    """Assistant message carrying this proposal, scoped to the project."""
    stmt = (
        select(Message)
        .where(Message.project_id == project_id, Message.proposal_id == proposal_id)
        .order_by(Message.seq.asc(), Message.created_at.asc())
        .limit(1)
    )
    message = db.scalars(stmt).first()
    if message is None:
        raise ProposalNotFoundError()
    return message


def _normalize_plan(message: Message) -> tuple[list[dict], dict | None, str | None]:
    """(edits, guardrail, base_version_id) from the stored edit_plan_json."""
    raw = message.edit_plan_json
    edits: list[dict] = []
    guardrail: dict | None = None
    base_id = message.base_resume_version_id
    if isinstance(raw, dict):
        if isinstance(raw.get("edits"), list):
            edits = [e for e in raw["edits"] if isinstance(e, dict)]
        if isinstance(raw.get("guardrail"), dict):
            guardrail = raw["guardrail"]
        base_id = base_id or raw.get("base_resume_version_id")
    elif isinstance(raw, list):
        edits = [e for e in raw if isinstance(e, dict)]
    if guardrail is None and isinstance(message.guardrail_issues_json, list):
        issues = [i for i in message.guardrail_issues_json if isinstance(i, dict)]
        guardrail = {"passed": True, "issues": issues}
    normalized: list[dict] = []
    for index, edit in enumerate(edits):
        item = dict(edit)
        if not item.get("edit_id"):
            item["edit_id"] = f"edit-{index + 1}"
        normalized.append(item)
    return normalized, guardrail, base_id


def _guardrail_failed_ids(guardrail: dict | None) -> set[str]:
    failed: set[str] = set()
    if guardrail:
        for issue in guardrail.get("issues") or []:
            if isinstance(issue, dict) and issue.get("edit_id"):
                failed.add(str(issue["edit_id"]))
    return failed


def _result_from_editor(entry: dict) -> ApplyEditResult:
    return ApplyEditResult(
        edit_id=str(entry.get("edit_id") or ""),
        applied=bool(entry.get("applied")),
        code=entry.get("code"),
        reason=entry.get("reason"),
        section_id=entry.get("section_id") or entry.get("section"),
        section_type=entry.get("section_type"),
        action=entry.get("action"),
    )


def _base_working_source(db: Session, storage, base_version: ResumeVersion) -> Path:  # noqa: ANN001
    if base_version.working_path:
        return storage.absolute_path(base_version.working_path)
    document = db.get(Document, base_version.source_document_id)
    if document is None or not document.stored_path:
        logger.warning("Apply: source document missing for version %s", base_version.id)
        raise InternalError()
    return storage.absolute_path(document.stored_path)


@router.post("/{proposal_id}/apply", response_model=ApplyProposalResponse, status_code=201)
def apply_proposal(
    request: Request,
    project_id: str,
    proposal_id: str,
    payload: ApplyProposalRequest | None = Body(default=None),
    db: Session = Depends(get_db),
) -> ApplyProposalResponse | JSONResponse:
    storage = request.app.state.file_storage
    project = get_project_or_404(db, project_id)
    message = _resolve_proposal(db, project_id, proposal_id)
    edits, guardrail, base_id = _normalize_plan(message)

    status = message.proposal_status
    if status in ("applied", "rejected", "invalid"):
        raise ProposalNotApplicableError()
    if guardrail is not None and guardrail.get("passed") is False:
        # Task 02.8 reconciliation: a PROPOSED subset with recorded rejected
        # items (passed=false) stays applyable — rejected items are not in
        # the persisted edits (issues carry edit_index, edit_id=null), and
        # per-edit failures are filtered below. Only when EVERY persisted
        # edit is guardrail-failing is the proposal invalidated outright.
        failing_ids = _guardrail_failed_ids(guardrail)
        if edits and all(str(e["edit_id"]) in failing_ids for e in edits):
            message.proposal_status = "invalid"
            db.commit()
            raise ProposalNotApplicableError()
    if not edits:
        raise ProposalNotApplicableError()
    if not base_id or base_id != project.current_resume_version_id:
        raise StaleResumeVersionError()
    base_version = db.get(ResumeVersion, base_id)
    if base_version is None or base_version.project_id != project_id:
        raise StaleResumeVersionError()

    # --- select edits (requested subset / all, minus guardrail failures) ---
    extra_results: list[ApplyEditResult] = []
    requested = payload.edit_ids if payload else None
    if requested is not None:
        by_id = {str(e["edit_id"]): e for e in edits}
        selected: list[dict] = []
        seen: set[str] = set()
        for rid in requested:
            if rid in seen:
                continue
            seen.add(rid)
            if rid in by_id:
                selected.append(by_id[rid])
            else:
                extra_results.append(
                    ApplyEditResult(
                        edit_id=rid,
                        applied=False,
                        code="unknown_edit_id",
                        reason="No edit with this id exists in the proposal.",
                    )
                )
    else:
        selected = list(edits)

    failed_ids = _guardrail_failed_ids(guardrail)
    if failed_ids:
        kept: list[dict] = []
        for edit in selected:
            if str(edit["edit_id"]) in failed_ids:
                extra_results.append(
                    ApplyEditResult(
                        edit_id=str(edit["edit_id"]),
                        applied=False,
                        code="guardrail_failed",
                        reason="This edit did not pass the factual guardrail.",
                        section_id=edit.get("section_id") or edit.get("section"),
                        section_type=edit.get("section_type"),
                        action=edit.get("action"),
                    )
                )
            else:
                kept.append(edit)
        selected = kept

    # --- build working copy + apply via Task 07 editor ---
    new_version_id = str(uuid.uuid4())
    versions_dir = storage.project_versions_dir(project.id)
    working_abs = versions_dir / f"{new_version_id}.docx"
    working_rel = f"generated/{project.id}/versions/{new_version_id}.docx"
    reconstructed_rel: str | None = None
    editor_result: dict | None = None
    try:
        parsed_internal = base_version.parsed_resume_json
        if base_version.source_format == "pdf":
            # PDF lineage: reconstruct DOCX (Task 07) -> re-parse for DOCX layout.
            from backend.document_engine.pdf_editor import build_reconstructed_docx

            reconstructed_abs = versions_dir / f"reconstructed-{new_version_id}.docx"
            reconstructed_rel = f"generated/{project.id}/versions/reconstructed-{new_version_id}.docx"
            build_reconstructed_docx(parsed_internal, str(reconstructed_abs))
            editor_parsed = parse_resume(str(reconstructed_abs))
            source_abs = reconstructed_abs
        else:
            editor_parsed = parsed_internal
            source_abs = _base_working_source(db, storage, base_version)

        editor = DocxEditor.from_copy(str(source_abs), str(working_abs), editor_parsed)
        # The reconstructed intermediate is fully copied now; discard it.
        if reconstructed_rel:
            storage.remove_document_file(reconstructed_rel)
            reconstructed_rel = None
        editor_result = editor.apply_edit_plan(selected)
        editor.save()
    except ResumeParseError as exc:
        mapped = map_parse_error(exc)
        exc.__traceback__ = None
        exc.__cause__ = None
        exc.__context__ = None
        storage.remove_document_file(working_rel)
        if reconstructed_rel:
            storage.remove_document_file(reconstructed_rel)
        raise mapped from None
    except EditApplicationError:
        logger.warning("Apply failed in editor for proposal %s", proposal_id, exc_info=True)
        storage.remove_document_file(working_rel)
        if reconstructed_rel:
            storage.remove_document_file(reconstructed_rel)
        raise InternalError() from None
    except BaseException:
        storage.remove_document_file(working_rel)
        if reconstructed_rel:
            storage.remove_document_file(reconstructed_rel)
        raise

    edit_results: list[ApplyEditResult] = [
        _result_from_editor(r) for r in (editor_result.get("results") or []) if isinstance(r, dict)
    ]
    applied_ids = [str(i) for i in (editor_result.get("applied_edit_ids") or [])]
    skipped_ids = [str(i) for i in (editor_result.get("skipped_edit_ids") or [])]
    for extra in extra_results:
        edit_results.append(extra)
        if not extra.applied and extra.edit_id not in skipped_ids:
            skipped_ids.append(extra.edit_id)

    if not applied_ids:
        # Zero-applied decision (see module docstring): 200, no new version.
        storage.remove_document_file(working_rel)
        response = ApplyProposalResponse(
            new_resume_version=None,
            applied_edit_ids=[],
            skipped_edit_ids=skipped_ids,
            edit_results=edit_results,
            warnings=[],
        )
        return JSONResponse(status_code=200, content=response.model_dump(mode="json"))

    # --- re-parse saved working copy (fresh layout indices) ---
    try:
        new_parsed = parse_resume(str(working_abs))
    except ResumeParseError as exc:
        mapped = map_parse_error(exc)
        exc.__traceback__ = None
        exc.__cause__ = None
        exc.__context__ = None
        storage.remove_document_file(working_rel)
        raise mapped from None
    except BaseException:
        storage.remove_document_file(working_rel)
        raise

    warnings = [
        Warning(code=str(w["code"]), message=str(w.get("message", "")))
        for w in (new_parsed.get("warnings") or [])
        if isinstance(w, dict) and w.get("code")
    ]
    next_number = (
        db.scalar(
            select(func.max(ResumeVersion.version_number)).where(
                ResumeVersion.project_id == project.id
            )
        )
        or 0
    ) + 1
    applied_edit_dicts = [e for e in selected if str(e["edit_id"]) in set(applied_ids)]
    new_version = ResumeVersion(
        id=new_version_id,
        project_id=project.id,
        source_document_id=base_version.source_document_id,
        base_version_id=base_version.id,
        proposal_id=proposal_id,
        created_by="edit_apply",
        source_format=new_parsed.get("source_format") or "docx",
        is_reconstructed=bool(new_parsed.get("is_reconstructed") or base_version.is_reconstructed),
        parsed_resume_json=new_parsed,
        plain_text=new_parsed.get("plain_text") or "",
        edit_plan_json={
            "proposal_id": proposal_id,
            "edits": applied_edit_dicts,
            "applied_edit_ids": applied_ids,
            "skipped_edit_ids": skipped_ids,
        },
        working_path=working_rel,
        version_number=int(next_number),
    )
    db.add(new_version)
    try:
        db.flush()  # insert version row before the projects pointer UPDATE (FK order)
        project.current_resume_version_id = new_version.id
        message.proposal_status = "applied"
        message.resulting_resume_version_id = new_version.id
        db.commit()
        db.refresh(new_version)
    except BaseException:
        db.rollback()
        storage.remove_document_file(working_rel)
        raise

    return ApplyProposalResponse(
        new_resume_version=ParsedResumeResponse.from_version(new_version),
        applied_edit_ids=applied_ids,
        skipped_edit_ids=skipped_ids,
        edit_results=edit_results,
        warnings=warnings,
    )


@router.get("/{proposal_id}", response_model=EditProposalDetailResponse)
def get_proposal(
    project_id: str,
    proposal_id: str,
    db: Session = Depends(get_db),
) -> EditProposalDetailResponse:
    """Additive GET (Task 10.1): full proposal for rendering historical cards.

    Resolved from the persisted assistant message row (scoped to project);
    never exposes internal paths/layout.
    """
    get_project_or_404(db, project_id)
    message = _resolve_proposal(db, project_id, proposal_id)
    edits, guardrail, base_id = _normalize_plan(message)

    if guardrail is not None:
        guardrail_response = EditGuardrailResponse(
            passed=bool(guardrail.get("passed", True)),
            issues=[
                GuardrailIssueResponse(
                    code=str(i.get("code") or "guardrail_rejected"),
                    message=str(i.get("message") or ""),
                    edit_id=i.get("edit_id"),
                    edit_index=i.get("edit_index"),
                )
                for i in (guardrail.get("issues") or [])
                if isinstance(i, dict)
            ],
        )
    elif isinstance(message.guardrail_issues_json, list):
        issues = [
            GuardrailIssueResponse(
                code=str(i.get("code") or "guardrail_rejected"),
                message=str(i.get("message") or i.get("reason") or ""),
                edit_id=i.get("edit_id"),
                edit_index=i.get("edit_index"),
            )
            for i in message.guardrail_issues_json
            if isinstance(i, dict)
        ]
        guardrail_response = EditGuardrailResponse(passed=len(issues) == 0, issues=issues)
    else:
        guardrail_response = EditGuardrailResponse(passed=True, issues=[])

    detail_edits: list[EditProposalDetailEdit] = []
    for index, edit in enumerate(edits):
        section_value = edit.get("section") or edit.get("section_id")
        detail_edits.append(
            EditProposalDetailEdit(
                edit_id=str(edit.get("edit_id") or f"edit-{index + 1}"),
                section=section_value,
                section_id=section_value,
                section_type=str(edit.get("section_type") or ""),
                action=str(edit.get("action") or "replace"),
                new_text=str(edit.get("new_text") or ""),
                rationale=str(edit.get("rationale") or ""),
                facts_used=[str(f) for f in (edit.get("facts_used") or [])]
                if isinstance(edit.get("facts_used"), (list, tuple))
                else [],
            )
        )
    plan = message.edit_plan_json if isinstance(message.edit_plan_json, dict) else {}
    return EditProposalDetailResponse(
        proposal_id=proposal_id,
        status=message.proposal_status or str(plan.get("status") or "proposed"),
        base_resume_version_id=base_id,
        resulting_resume_version_id=message.resulting_resume_version_id,
        intent=message.intent,
        edits=detail_edits,
        guardrail=guardrail_response,
        created_at=message.created_at,
    )


@router.post("/{proposal_id}/reject", response_model=RejectProposalResponse, status_code=200)
def reject_proposal(
    project_id: str,
    proposal_id: str,
    db: Session = Depends(get_db),
) -> RejectProposalResponse:
    get_project_or_404(db, project_id)
    message = _resolve_proposal(db, project_id, proposal_id)
    if message.proposal_status == "applied":
        raise ProposalNotApplicableError()
    if message.proposal_status != "rejected":
        message.proposal_status = "rejected"
        db.commit()
    return RejectProposalResponse(proposal_id=proposal_id, status="rejected")
