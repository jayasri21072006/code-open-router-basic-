---
name: project-management
description: Use when coordinating AI Resume Architect development — task delegation to specialised agents, milestone/dependency tracking, evidence-based progress, and development documentation.
---

# Project Management — Orchestrated, Evidence-Based Delivery

## When to use
Planning/sequencing work, delegating tasks, tracking milestones, auditing agent outputs, maintaining `DEVELOPMENT_PLAN.md`/`README.md` status.

## Orchestration model
- The orchestrator coordinates; specialists execute. Delegate by agent responsibility map (`.opencode/agents/`): architect → design/contracts; backend-developer → FastAPI; frontend-developer → React UI; ai-engineer → Gemini/conversation/matching; document-engineer → parsing/editing/generation; qa-engineer → tests only; project-manager → tracking/audits.
- One owner per file at a time: never let two agents edit the same file concurrently. Resolve conflicts through the architect; shared files (`schemas.py`, `DEVELOPMENT_PLAN.md`) have a single named owner per round.
- Independent tasks run in parallel (with disjoint files); dependent tasks wait for their contracts (Delegation Rule 3). Read every agent output before marking anything done.

## Dependency management (current graph, Tasks 01–12 ↔ Milestones 1–8)
```
M1: 01 Architecture ─► 02 Backend Foundation
M2: 02 ─┬─► 03 Resume Parsing ─────────┐
        └─► 04 JD Analysis ─► 05 Matching ─► 06 Gemini Agent ─► M4 Conversational Editing
M5: 03 + 06-EditPlan-contract ─► 07 Editing Engine ─► 08 One-Page Generation
M6: 02 + 06 + 08 ─► 09 Frontend ─► 10 Integration
M7: 02–10 ─► 11 QA ─► M8: 12 Final Integration/Release
```
Notable soft edges: Task 07 needs Task 06's frozen `EditPlan` contract (buildable against fixture plans keyless); Task 09's shell may early-start after Task 02 while its completion stays gated on 06+08; Task 04's file extraction shares Task 03's extraction utilities (contract first, then parallel).

## Evidence-based progress (never fabricate)
- Status values only: done (with evidence), in progress, pending, blocked (with blocker + owner + decision needed).
- Evidence = test command + result, file existence/content check, or API round-trip — recorded in the tracker row. "Agent said it's done" is not evidence; inspect, run/verify where the role permits, then record.
- Keep blockers explicit with escalation path: R1 Python 3.10.11 32-bit (gate: Task 02 wheel check; decision: 64-bit install only if wheels fail) · R2 LibreOffice absent (Task 08 decision: install vs labelled-unverified DOCX) · Gemini key absent (Task 06 live-testing gate only; mocked path proceeds).

## Milestone discipline
For each milestone: identify tasks → assign agents → define dependencies → execute → review outputs → run tests (qa-engineer) → update tracker/plan → report to user. No milestone is "complete" while a downstream gate (one-page verification, formatting preservation) is unverified — label it unverified instead.

## Documentation duties
- `DEVELOPMENT_PLAN.md`: phase/task status, graph, gates. `README.md`: setup/runbook + honest limitations. `ARCHITECTURE.md`: architect-owned decisions/ADRs; propose, don't silently rewrite.
- Every gate/decision change noted where the next agent will find it; stale docs are a defect — fix or flag them in the same round.

## Common mistakes to avoid
- Marking incomplete work complete, or phase-complete because the UI demos well while documents are unproven.
- Starting dependent tasks on assumed contracts ("backend will probably return…") instead of locked schemas.
- One agent doing every role (orchestrator writing all code) — defeats specialisation and review.
- Hidden blockers surfacing late (missing LibreOffice/key discovered at generation time instead of Phase 1 health checks).
- Scope creep without an ADR/user approval (new agents, frameworks, formats).

## Quality checklist
- [ ] Tracker reflects inspected reality (files + test evidence), statuses honest.
- [ ] Next task is unambiguous, with owner agent and entry conditions met.
- [ ] Blockers have owners/decisions recorded; user decisions requested at the right gate, not before.
- [ ] No two agents editing the same file in one round; conflicts routed to architect.
- [ ] Reports to user: done-evidence, pending, blocked, next step — in that order.
