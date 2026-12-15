---
name: conversational-agents
description: Use when building the conversational resume editor — conversation memory, context assembly, multi-turn follow-ups, EditPlan generation, tool orchestration, and anti-hallucination guardrails.
---

# Conversational Agents — AI Resume Architect Editor Agent

## When to use
Work on `backend/agents/conversation_agent.py` and the chat flow (`routes/chat.py`, `gemini_service` prompts).

## Architecture stance (from ARCHITECTURE.md §4)
This project has ONE LLM agent (the Conversational Resume Editor). Everything else it needs — parsing, matching, document writing, validation — is deterministic services it calls. Do not introduce a multi-agent framework, agent-to-agent messaging, or autonomous sub-agents. The agent's only power to change the resume is emitting a validated `EditPlan` that the document engine applies.

## Conversation memory & context management
- Memory is rebuilt per turn from the database, never from a live provider chat session: system instruction + current structured state (`ParsedResume` relevant sections, `ParsedJD`, latest `AnalysisReport`) + recent turns from `messages` table + running summary of older turns.
- State must survive server restarts and page refreshes: if it only exists in the Gemini session or in-memory, it is a bug.
- Version awareness: each turn references the current `ResumeVersion`; after edits are applied and a new version created, follow-ups operate on the new version and re-running matching shows the delta.
- The user must never have to repeat the resume, JD, or earlier instructions — if context is missing, fetch it from state; if truly absent, ask once.

## Multi-turn interaction patterns
- Interpret follow-ups against state ("make it shorter", "focus more on Python", "undo that" → last EditPlan/version). Resolve anaphora from conversation + current sections, not from the single latest message.
- For ambiguous instructions ("improve it"), either propose concrete section-level changes with rationale, or ask one targeted clarifying question — do not silently rewrite everything.
- Support revision rounds: propose → user approves/edits/rejects → apply → explain → offer re-score. Applied edits are never silent; rejected edits leave the document untouched.
- Recognise the "generate final resume" intent and hand off to `document_generator` + validator instead of describing generation in text.

## Tool/service orchestration
- Orchestration order per turn: assemble context → Gemini structured reply (`EditPlan` + user-facing text) → Pydantic validation → factual guardrails → (on approval) document engine applies → validator checks → analyzer optionally re-scores.
- The agent explains proposed modifications in plain language tied to the JD ("emphasising SQL because the JD lists it as required") — traceability builds trust and catches bad edits.
- Fail soft: if Gemini is unavailable or output is invalid after repair-retry, reply with an honest error and keep state unchanged.

## Anti-hallucination guardrails (mandatory, deterministic)
Post-validate every `EditPlan.new_text` against source facts before it can be applied:
- Extract numbers/metrics, dates, and proper-noun-like tokens (employers, institutions, titles) from `new_text`; any token not present in the source resume or user-supplied facts → flag/reject that edit with reason.
- Skills mentioned must exist in the source resume (emphasis/reordering is allowed; adding a new skill is not).
- Rewrites may rephrase and reorder, and strengthen verbs — they may not add achievements, tools, or results.
Report guardrail rejections to the user transparently ("I can't add 'led a team of 5' — that's not in your resume").

## Reliable agent behaviour
- Deterministic where possible: intent routing for obvious commands (generate, download, re-analyse) can be matched in code before spending tokens.
- Idempotent approvals: applying the same approved EditPlan twice must not duplicate text — plans carry target section + version checks.
- Every turn is persisted (user message, agent reply, EditPlan, outcome) so history and audits are reconstructable.

## Common mistakes to avoid
- Storing conversation only in a provider session or frontend state.
- Letting the LLM apply edits directly to files or invent a "current version".
- Agreeing with false premises in user messages ("add my AWS certification" when none exists) instead of checking facts.
- Rewriting the whole resume for a section-scoped request.
- Multi-agent complexity (planner/worker/critic chains) for what is one orchestrated turn.

## Quality checklist
- [ ] Follow-up instructions resolve correctly across ≥3 turns (tested with fakes + live smoke if key available).
- [ ] Memory survives restart/refresh (DB-backed); user never repeats context.
- [ ] A deliberately hallucinating mock EditPlan is blocked by guardrails with a clear reason.
- [ ] Edits apply only via approved EditPlans to a new version; originals untouched.
- [ ] "Generate final resume" intent hands off to generation/validation, not text claims.
