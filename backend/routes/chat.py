"""Chat endpoints (§9.2 #19, #20; §9.5).

Pre-check order for POST (both modes, before any Gemini call / stream):
project 404 → idempotency replay → 409 RESUME_REQUIRED → 503
GEMINI_NOT_CONFIGURED envelope (pre-stream; configured-ness comes from
``Settings``, so an explicitly keyless app stays keyless even if the
process env inherited a key). Typed agent/Gemini errors map via their
``code``/``http_status`` attributes to the §9.7 envelope with our own
user-safe messages.

Guardrail reconciliation (Task 06 recommendation, adopted): the agent
returns the guardrail-*passing subset* plus per-item results for rejected
items. We persist that subset as a ``proposed`` proposal with rejected
items recorded in ``guardrail.issues`` (``passed`` = no rejections; issues
carry ``edit_index`` with ``edit_id=null`` since rejected items never enter
the subset). Apply accepts such subsets (per-edit filtering in
edit_plans.py); a proposal can never be proposed-state with zero valid
edits (no proposal is persisted then).

SSE mode emits exactly one ``token`` event (the full reply text) then one
``done`` event with the persisted ChatTurnResponse, then closes — after
``handle_turn`` + persistence (stream_chat is deliberately not used).
Patch point for tests: ``ConversationAgent.handle_turn``.
"""

from __future__ import annotations

import json
import logging
import uuid

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.agents.conversation_agent import ConversationAgent
from backend.models.database import get_db
from backend.models.orm_models import AnalysisReport, Message, ResumeVersion
from backend.models.schemas import (
    ChatHistoryResponse,
    ChatMessageCreate,
    ChatTurnResponse,
    EditGuardrailResponse,
    EditPlanEditResponse,
    EditProposalResponse,
    GuardrailIssueResponse,
    MessageResponse,
)
from backend.routes.analysis import _parsed_jd_for
from backend.routes.projects import get_project_or_404
from backend.services.gemini_service import GeminiService
from backend.utils.errors import (
    AppError,
    GeminiNotConfiguredError,
    GeminiQuotaExceededError,
    GeminiUpstreamError,
    ResumeRequiredError,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/projects/{project_id}/chat", tags=["chat"])

_INTENT_WIRE = {
    "edit": "edit_proposal",
    "edit_proposal": "edit_proposal",
    "clarify": "clarification",
    "clarification": "clarification",
    "chat": "answer",
    "answer": "answer",
    "generate_request": "generate_request",
}

_ACTION_WIRE = {
    "emphasize": "reorder_emphasis",
    "emphasise": "reorder_emphasis",
    "emphasis": "reorder_emphasis",
    "reorder": "reorder_emphasis",
    "add": "append",
}


def _wire_intent(intent: object) -> str:
    return _INTENT_WIRE.get(str(intent or "").strip().lower(), "answer")


def _wire_action(action: object) -> str:
    value = str(action or "").strip().lower()
    return _ACTION_WIRE.get(value, value or "replace")


def _make_agent(request: Request) -> ConversationAgent:
    """Patch point for tests (patch ConversationAgent.handle_turn)."""
    return ConversationAgent(GeminiService(api_key=request.app.state.settings.gemini_api_key))


def _proposal_from_message(message: Message) -> EditProposalResponse | None:
    if not message.proposal_id:
        return None
    plan = message.edit_plan_json if isinstance(message.edit_plan_json, dict) else {}
    raw_guardrail = plan.get("guardrail") if isinstance(plan.get("guardrail"), dict) else {}
    issues = [
        GuardrailIssueResponse(
            code=str(i.get("code") or "guardrail_rejected"),
            message=str(i.get("message") or ""),
            edit_id=i.get("edit_id"),
            edit_index=i.get("edit_index"),
        )
        for i in (raw_guardrail.get("issues") or [])
        if isinstance(i, dict)
    ]
    edits = [
        EditPlanEditResponse(
            edit_id=str(e.get("edit_id") or f"edit-{index + 1}"),
            section_id=e.get("section_id") or e.get("section"),
            section_type=str(e.get("section_type") or ""),
            action=str(e.get("action") or "replace"),
            new_text=str(e.get("new_text") or ""),
            rationale=str(e.get("rationale") or ""),
            facts_used=[str(f) for f in (e.get("facts_used") or [])] if isinstance(e.get("facts_used"), (list, tuple)) else [],
        )
        for index, e in enumerate([x for x in (plan.get("edits") or []) if isinstance(x, dict)])
    ]
    return EditProposalResponse(
        proposal_id=message.proposal_id,
        base_resume_version_id=message.base_resume_version_id or plan.get("base_resume_version_id") or "",
        status=message.proposal_status or str(plan.get("status") or "proposed"),
        summary=str(plan.get("summary") or ""),
        edits=edits,
        guardrail=EditGuardrailResponse(passed=bool(raw_guardrail.get("passed", True)), issues=issues),
        created_at=message.created_at,
    )


def _turn_from_messages(user: Message, assistant: Message) -> ChatTurnResponse:
    return ChatTurnResponse(
        user_message=MessageResponse.from_message(user),
        assistant_message=MessageResponse.from_message(assistant),
        proposal=_proposal_from_message(assistant),
    )


def _find_existing_turn(db: Session, project_id: str, client_message_id: str) -> ChatTurnResponse | None:
    """Idempotency replay: stored turn for (project, client_message_id)."""
    user = db.scalars(
        select(Message)
        .where(
            Message.project_id == project_id,
            Message.client_message_id == client_message_id,
            Message.role == "user",
        )
        .order_by(Message.seq.asc())
        .limit(1)
    ).first()
    if user is None:
        return None
    assistant = db.scalars(
        select(Message)
        .where(
            Message.project_id == project_id,
            Message.seq == user.seq + 1,
            Message.role == "assistant",
        )
        .limit(1)
    ).first()
    if assistant is None:
        assistant = db.scalars(
            select(Message)
            .where(
                Message.project_id == project_id,
                Message.seq > user.seq,
                Message.role == "assistant",
            )
            .order_by(Message.seq.asc())
            .limit(1)
        ).first()
    if assistant is None:
        return None
    return _turn_from_messages(user, assistant)


def _map_agent_error(exc: Exception) -> AppError:
    code = getattr(exc, "code", None)
    logger.warning("Chat agent failed: code=%s", code or type(exc).__name__)
    if code == "GEMINI_NOT_CONFIGURED":
        return GeminiNotConfiguredError()
    if code == "GEMINI_QUOTA_EXCEEDED":
        return GeminiQuotaExceededError()
    status = getattr(exc, "http_status", None)
    if code and isinstance(status, int) and 400 <= status < 600:
        return AppError(code=str(code), status_code=status, message=GeminiUpstreamError.default_message)
    return GeminiUpstreamError()


def _sse_response(turn: ChatTurnResponse) -> StreamingResponse:
    def events():
        yield f"event: token\ndata: {json.dumps({'delta': turn.assistant_message.content})}\n\n"
        yield f"event: done\ndata: {turn.model_dump_json()}\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/messages", response_model=ChatTurnResponse, status_code=201)
def send_message(
    request: Request,
    project_id: str,
    payload: ChatMessageCreate,
    stream: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> ChatTurnResponse | StreamingResponse:
    project = get_project_or_404(db, project_id)
    wants_sse = stream or "text/event-stream" in (request.headers.get("accept") or "").lower()

    # Idempotency replay BEFORE resume/config checks (stored turn wins).
    if payload.client_message_id:
        existing = _find_existing_turn(db, project_id, payload.client_message_id)
        if existing is not None:
            return _sse_response(existing) if wants_sse else existing

    if not project.current_resume_version_id:
        raise ResumeRequiredError()
    version = db.get(ResumeVersion, project.current_resume_version_id)
    if version is None or version.project_id != project_id:
        raise ResumeRequiredError()

    settings = request.app.state.settings
    if not settings.gemini_configured:
        raise GeminiNotConfiguredError()

    # --- context (last 10 messages, seq order) ---
    history_rows = (
        db.scalars(
            select(Message)
            .where(Message.project_id == project_id)
            .order_by(Message.seq.desc())
            .limit(10)
        )
        .all()
    )
    history = [{"role": m.role, "content": m.content} for m in reversed(history_rows)]

    parsed_jd = None
    if project.active_jd_document_id:
        from backend.models.orm_models import Document

        jd_doc = db.get(Document, project.active_jd_document_id)
        if jd_doc is not None and jd_doc.project_id == project_id:
            parsed_jd = _parsed_jd_for(jd_doc)

    latest_report = db.scalars(
        select(AnalysisReport)
        .where(AnalysisReport.project_id == project_id)
        .order_by(AnalysisReport.created_at.desc(), AnalysisReport.id.desc())
        .limit(1)
    ).first()
    analysis = latest_report.report_json if latest_report is not None else None

    agent = _make_agent(request)
    try:
        result = agent.handle_turn(
            payload.content,
            version.parsed_resume_json,
            parsed_jd=parsed_jd,
            analysis=analysis,
            history=history,
            current_version_id=version.id,
            client_message_id=payload.client_message_id,
        )
    except Exception as exc:
        raise _map_agent_error(exc) from None

    reply_text = str(result.get("reply_text") or "")
    wire_intent = _wire_intent(result.get("intent"))
    raw_edits = result.get("edit_plan")
    subset = [e for e in raw_edits if isinstance(e, dict)] if isinstance(raw_edits, list) else []
    guardrail_results = result.get("guardrail_results") or []
    issues: list[dict] = []
    for entry in guardrail_results:
        if isinstance(entry, dict) and not entry.get("ok", True):
            reasons = entry.get("reasons") or []
            issues.append(
                {
                    "code": "guardrail_rejected",
                    "message": "; ".join(str(r) for r in reasons) or "Rejected by the factual guardrail.",
                    "edit_id": None,
                    "edit_index": entry.get("edit_index"),
                }
            )
    guardrail_passed = len(issues) == 0

    proposal_id: str | None = None
    plan: dict | None = None
    stored_edits: list[dict] = []
    if subset:
        proposal_id = str(uuid.uuid4())
        for index, item in enumerate(subset):
            section_value = item.get("section_id") or item.get("section")
            stored_edits.append(
                {
                    "edit_id": f"e{index + 1}",
                    "section_id": section_value,
                    "section": section_value,
                    "section_type": str(item.get("section_type") or ""),
                    "action": _wire_action(item.get("action")),
                    "new_text": str(item.get("new_text") or ""),
                    "rationale": str(item.get("rationale") or ""),
                    "facts_used": [str(f) for f in (item.get("facts_used") or [])]
                    if isinstance(item.get("facts_used"), (list, tuple))
                    else [],
                }
            )
        plan = {
            "proposal_id": proposal_id,
            "base_resume_version_id": version.id,
            "status": "proposed",
            "summary": reply_text[:280],
            "edits": stored_edits,
            "guardrail": {"passed": guardrail_passed, "issues": issues},
        }

    base_seq = db.scalar(select(func.max(Message.seq)).where(Message.project_id == project_id)) or 0
    user_message = Message(
        project_id=project_id,
        seq=int(base_seq) + 1,
        role="user",
        content=payload.content,
        client_message_id=payload.client_message_id,
    )
    assistant_message = Message(
        project_id=project_id,
        seq=int(base_seq) + 2,
        role="assistant",
        content=reply_text,
        intent=wire_intent,
        proposal_id=proposal_id,
        proposal_status="proposed" if proposal_id else None,
        base_resume_version_id=version.id if proposal_id else None,
        edit_plan_json=plan,
        guardrail_issues_json=issues or None,
    )
    db.add(user_message)
    db.add(assistant_message)
    db.commit()
    db.refresh(user_message)
    db.refresh(assistant_message)

    turn = _turn_from_messages(user_message, assistant_message)
    return _sse_response(turn) if wants_sse else turn


@router.get("/messages", response_model=ChatHistoryResponse)
def chat_history(
    project_id: str,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> ChatHistoryResponse:
    get_project_or_404(db, project_id)
    total = (
        db.scalar(select(func.count()).select_from(Message).where(Message.project_id == project_id))
        or 0
    )
    # Oldest→newest within the page (§9.5 #20).
    stmt = (
        select(Message)
        .where(Message.project_id == project_id)
        .order_by(Message.seq.asc(), Message.id.asc())
        .limit(limit)
        .offset(offset)
    )
    rows = db.scalars(stmt).all()
    return ChatHistoryResponse(
        items=[MessageResponse.from_message(m) for m in rows],
        total=int(total),
        limit=limit,
        offset=offset,
    )
