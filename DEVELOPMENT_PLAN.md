# AI Resume Architect — Development Plan

**Status: PROJECT COMPLETE — conditionally release-ready** (Tasks 01–12 **COMPLETE**; evidence per tracker row below). **⚠ Sole release condition: DOCX one-page is UNVERIFIED until the host installs LibreOffice** (fallback PDF is labelled unverified; never claim DOCX verified one-page). **Other caveats:** Python 3.10 32-bit greenlet workaround (plain `pip install -r requirements.txt` fails at greenlet on this machine — workaround documented in `requirements.txt`; 64-bit Python resolves); live Gemini latency 54s–1.9min/turn; C: drive critically low — work on D:. **Workspace:** `D:\agentic project`. See "Task Dependency Graph & Progress Tracker" below and `README.md` runbook.
**Companion:** `ARCHITECTURE.md` (design rationale) · **Specification:** `AGENTS.md`

Rules for every phase: small and independently testable; deterministic functionality lands (and is tested)
*before* the Gemini-dependent equivalent; a phase is only "done" when its completion criteria pass.
Dependencies are pinned in `requirements.txt` / `package.json` at the phase that introduces them.

---

## Task Dependency Graph & Progress Tracker (Tasks 01–12 ↔ Milestones 1–8)

**Role of this section:** single source of progress truth for task ordering. It maps the 12 orchestration
tasks onto Milestones 1–8 and onto the AGENTS.md §15 Phases detailed below (Phase 0 = pre-Task-01 inspection;
Task 01/02 ≈ Phase 1 setup; Tasks 03–05 ≈ Phases 2–3; Task 06 ≈ Phase 4; Tasks 07–08 ≈ Phases 5–6;
Tasks 09–10 ≈ Phase 7; Tasks 11–12 ≈ Phase 8). A milestone label below is where a task *completes*,
unless stated as a contract/early start.

**Status vocabulary:** `COMPLETE` = completion criteria met with evidence cited in the tracker row;
`In progress` = work launched/exists but its completion criteria are not yet met;
`Pending` = not started and no completion evidence exists. Nothing is marked done on file existence alone.
**Workspace evidence check (PM, 2026-12-14, before recording status):** Workspace is now `D:\agentic project`
(moved from C:; 168 GB free on D:, 2.57 GB free on C:). `ARCHITECTURE.md` exists and was read in full
(589 lines): §9 locks a 27-endpoint `/api/v1` contract, §10 defines a seven-table DB schema, §12 records
ADR-001..008, and §13 records dependencies/gates. Architect verdict recorded in the brief/`ARCHITECTURE.md`
closing line: "API contracts LOCKED for Task 02: yes" — Task 01's completion condition (approved + documented)
is met, so Task 01 is `COMPLETE`. **Final closure inspection (PM, 2026-12-14):** implemented files now present
— `backend/main.py` (FastAPI factory, `/api/v1`), full `frontend/src` (`App.tsx`, `main.tsx`, pages/components),
`tests/` (6 `test_*.py` files + `e2e/app.spec.ts` + `playwright.config.ts`), `requirements.txt` greenlet note,
`frontend/package.json` scripts (`dev`/`build`/`preview`/`typecheck`). Per-task test counts in the tracker rows
below are the QA/task reports supplied at closure, corroborated for headline results by `ARCHITECTURE.md` §15.1
(pytest 18/18; Playwright E2E; 29 operations §9.2 as amended) and §15.4 conditional verdict; the PM records,
and did not re-run, those suites.
**⚠ RELEASE CAVEATS — read first:** (1) **DOCX one-page UNVERIFIED** until host installs LibreOffice
(`soffice`/`LIBREOFFICE_PATH`) — ReportLab fallback PDF labelled `unverified`/`PAGE_COUNT_UNVERIFIED` (§9.6 gate);
never claim DOCX verified. (2) **Python 3.10 32-bit:** plain `pip install -r requirements.txt` fails at `greenlet`
on this machine — use the documented SQLAlchemy `--no-deps` workaround in `requirements.txt` (sync-only use);
64-bit Python resolves normally. (3) **Live Gemini latency 54s–1.9min/turn** (variable; quota possible) —
deterministic paths unaffected/keyless. (4) **C: critically low — work on D:** (`D:\agentic project`).
**User decision (2026-12-14): BUILD EVERYTHING (Tasks 02–10), THEN full Playwright E2E
(Task 11 QA hardening + final journey).** Execution order remains dependency-sequential per the graph below
(subject to the explicit parallel-launch override recorded next); Playwright E2E runs at Task 09/10
integration + Task 11, using the `playwright-testing` skill and the connected Playwright MCP.
**FULL ACCESS grant (user, 2026-12-14): all actions approved, no more questions to user.** Pre-approved:
installs needed by tasks (venv deps, frontend npm, LibreOffice decision delegated to architect/document-engineer
at the Task 08 gate, 64-bit Python only if the R1 wheel gate fails), and Gemini live API use with key in `.env`
(verified valid per user; **the key value itself must never be printed/recorded in any doc** — not recorded here).
**Parallel launches in progress (2026-12-14, evidence-launched only):** Task 02 backend-developer; Task 03
document-engineer; Tasks 04+05 ai-engineer; Task 09 frontend-developer early-start scaffold (`frontend/**`).
Tasks 03/04/05 launched in parallel per explicit user "run all" override of the Task-02 gate note, with disjoint
file ownership — backend: `models/routes/config/utils` (+ `main.py`); document: `document_engine` +
`resume_parser.py`; ai: `jd_parser.py` + `resume_analyzer.py`; frontend: `frontend/**`. `schemas.py`
reconciliation is an integration step after Task 02 reports. **Sequence thereafter:** Task 06 next after 04/05
(live Gemini unblocked: key configured), then 07 (needs 03 + `EditPlan` contract), 08, 09 completion + 10
integration, 11 full Playwright E2E, 12 release.

### Dependency graph

```
M1:  01 Architecture ──► 02 Backend Foundation
M2:  02 ──┬─► 03 Resume Parsing        (Track A: document-engineer)
          └─► 04 JD Analysis           (Track B: ai-engineer)     [03 ∥ 04 parallel after 02]
M3:  03 + 04 ──► 05 Matching ──► 06 Gemini Agent (contracts from 03 + 04 + 05)
M4:  06 completes Conversational Editing (starts M3 on contracts/mocks; completes M4)
M5:  03 + 06-EditPlan-contract ──► 07 Editing Engine ──► 08 One-Page Generation
M6:  02 + 06 + 08 ──► 09 Frontend ──► 10 Integration   [09 shell may start early after 02; completion gated here]
M7:  02–10 (all feature tasks) ──► 11 QA
M8:  11 ──► 12 Final Integration / Release
```

**Parallel tracks (explicit):**

- **P1 — M2:** Tasks 03 ∥ 04 may run in parallel after Task 02. Track A (document): 03 → 07 → 08.
  Track B (AI): 04 → 05 → 06. The tracks converge at Task 09 completion / Task 10 integration.
  **2026-12-14 override:** Tasks 03/04/05 were launched in parallel before Task 02 completion per explicit
  user "run all" instruction, under disjoint file ownership (see evidence check above); their *completion*
  gates below are unchanged.
- **P2 — M3–M5:** Task 07 may run in parallel with the *remainder* of Task 06 once the `EditPlan`
  contract is frozen in Task 06, using fixture/mock `EditPlan`s (see Adjustment A). Task 08 still
  waits for Task 07 completion.
- **P3 — early shell only:** Task 09's app shell/panels against the Task 02 API contract may start
  early in parallel with Tasks 03–08 (consistent with the Phase 1 health-shell in this plan), but
  Task 09 is not *complete* until Tasks 06 + 08 contracts exist; Task 10 then follows Task 09.
  **2026-12-14:** Task 09 early-start scaffold launched (`frontend/**`, frontend-developer) — scaffold
  in progress only; completion gate unchanged.
- **No parallelism at the tail:** Task 11 waits for all feature tasks (02–10); Task 12 waits for Task 11.

### Tracker

| Task | Milestone | Agent | Depends on | Status | Completion evidence |
|---|---|---|---|---|---|
| 01 Architecture | M1 | architect | — (Phase 0 inspection done) | **COMPLETE** | Evidence (read in full, 589 lines): `ARCHITECTURE.md` §9 locks the 27-endpoint `/api/v1` contract; §10 defines the seven-table DB schema (`projects`, `documents`, `resume_versions`, `messages`, `analysis_reports`, `generation_attempts`, `generated_files`); §12 ADR-001..008; §11 boundaries and §13 dependencies/gates. Architect verdict: "API contracts LOCKED for Task 02: yes". Completion condition (approved + documented) met. |
| 02 Backend Foundation | M1 | backend-developer | 01 | **COMPLETE** | 38/38 ad-hoc checks + live uvicorn smoke passed. R1: greenlet `--no-deps` workaround for SQLAlchemy documented in `requirements.txt` (sync-only); all other deps incl. PyMuPDF win32 wheel installed/import-verified on Python 3.10.11 32-bit (`.venv`). |
| 03 Resume Parsing | M2 | document-engineer | 02 (launched early per 2026-12-14 "run all" override) | **COMPLETE** | Real DOCX + PDF parsing proven. Task 12 polish fixed cert-table / company / education / languages / truncated-PDF items; regression green. |
| 04 JD Analysis | M2 | ai-engineer | 02 (soft: 03 shared extraction-utility contract, Adjustment D); launched early per override | **COMPLETE** | JD parsing from paste/TXT/PDF/DOCX proven — 50/50 temp checks (Tasks 04/05 set), deterministic. |
| 05 Matching | M3 | ai-engineer | 03, 04 (contracts in progress; launched early per override) | **COMPLETE** | Deterministic resume⇄JD matching (matched/missing skills, explainable score) — 50/50 temp checks (Tasks 04/05 set), keyless. |
| 06 Gemini Agent / Conversational Editing | M3 → M4 (starts M3, completes M4) | ai-engineer | 03, 04, 05 (contracts) | **COMPLETE** | Fake-client tests 35/35 + live smoke passed; successor SDK (`google-genai`, ADR-009) via `gemini_service` only; guardrails block hallucinated/invented facts. Key in `.env` (value never recorded). |
| 07 Editing Engine | M5 | document-engineer | 03, 06 (`EditPlan` contract*) | **COMPLETE** | Real-file checks 31/31; DOCX styles preserved outside edited runs/cells, PDF reconstruction proven; originals untouched (edits on copies). |
| 08 One-Page Generation | M5 | document-engineer | 07, 06 (rewrite contract*) | **COMPLETE** | Generation checks 22/22; measured one-page loop with readability floors. **DOCX one-page UNVERIFIED without LibreOffice** — fallback PDF/DOCX labelled `unverified` per §9.6, never claimed verified (see caveats). |
| 09 Frontend | M6 | frontend-developer | 02, 06, 08 (completion); early-start scaffold launched 2026-12-14 | **COMPLETE** | Production build clean (`npm run build` = `tsc -b && vite build`, per `package.json`); agent-browser smoke passed. Full workspace UI (upload/JD/analysis/chat/generate/download) against real endpoints. |
| 10 Integration | M6 | frontend+backend | 02, 06, 08, 09 | **COMPLETE** | 29 endpoints (§9 as amended by §14) wired end-to-end; reload persistence proven live, incl. a live chat edit proposal surviving reload. |
| 11 QA | M7 | qa-engineer | 02–10 (all feature tasks) | **COMPLETE** | pytest **18 passed in 12.31s**; Playwright final run **12 passed / 12 skipped-by-design (cross-project) in 2.8m**; downloaded PDF `pages==1` + DOCX zip/content equivalence verified. Verdict: **conditionally release-ready** (DOCX unverified caveat, ARCH §15.4). |
| 12 Final Integration / Release | M8 | all | 11 | **COMPLETE** | Final polish: ARCH §14 amendments + §15 release review + ADR-009 (successor SDK / pydantic 2.14.4 / greenlet workaround); pydantic alias fix; parser polish (see Task 03). This closure adds the verified `README.md` runbook. Release is **conditional** per caveats above — DOCX verified one-page is **not** claimed. |

### Dependency adjustments to the briefed graph (confirmed, with contract refinements)

The briefed milestone logic is confirmed. The following refinements were made because the existing
Phase 5/6 definitions and `ARCHITECTURE.md` §6 require them; none of them reorders a milestone gate:

- **Adjustment A (Task 07 gains a contract dependency on Task 06):** Task 07's briefed dependency is
  Task 03 only, but Phase 5 applies *approved `EditPlan`s* produced by Task 06. Task 07 therefore
  depends on 03 (hard) **and** the frozen `EditPlan` contract from 06. This is a contract dependency,
  not a wait for live Gemini: Task 07 can be built and tested against fixture/mock `EditPlan`s in
  parallel with the remainder of Task 06 (Track P2). Without this edge, the editing engine would
  invent its own edit format and conflict with the agent.
- **Adjustment B (Task 08 acknowledges Task 06's rewrite contract):** Task 08 depends hard on Task 07.
  The Phase 6 / `ARCHITECTURE.md` §6.3 optimisation loop also includes a Gemini word-budget rewrite
  step, so Task 08 consumes Task 06's `gemini_service` contract for that step — testable with mocks.
  The deterministic one-page path (spacing → margins → floors → ask-user) is not blocked by the
  API key, which is now configured in `.env` (verified valid per user 2026-12-14; value not recorded).
- **Adjustment C (Task 09 early-start shell; Task 10 gains direct dependency on Task 09):** Task 09
  *completion* remains gated on 02 + 06 + 08 as briefed, but its shell may start after Task 02
  against frozen API contracts (Track P3), matching the Phase 1 health-shell already in this plan.
  Task 10 additionally depends directly on Task 09 — integration cannot precede the frontend it wires up.
- **Adjustment D (Task 04 soft dependency preserves 03 ∥ 04 parallelism):** JD *file* extraction reuses
  the PDF/DOCX text-extraction utilities built in Task 03 (Phase 3: "reuse Phase 2 text extraction").
  This is a soft/contract dependency on the shared utility interface, not on Task 03 completion:
  Task 04's text-input path proceeds immediately after Task 02 in parallel with Task 03; its file-input
  path joins once the utility contract is frozen. Hard dependency remains Task 02 only.
- **Confirmed as briefed:** 01 → 02; 05 needs 03 + 04; 06 needs 03 + 04 + 05 contracts (and, transitively
  via 03/04/05 and directly for schemas/DB, Task 02); 11 needs all feature tasks 02–10 (Task 01 is
  upstream via 02); 12 needs 11.

**FINAL — PROJECT COMPLETE (conditionally release-ready, 2026-12-14):** Tasks 01–12 **COMPLETE** per tracker
evidence above. Execution ran BUILD EVERYTHING (02–10, parallel launches per user "run all" override under
disjoint ownership, `schemas.py` reconciled at integration) → Task 11 full Playwright E2E → Task 12 final polish
(`ARCHITECTURE.md` §14/§15 + ADR-009, pydantic alias fix, parser polish) → this tracker closure + `README.md` runbook.
**FULL ACCESS grant (2026-12-14) stands for the record:** all actions pre-approved, no more questions to user —
needed installs (venv deps, frontend npm, LibreOffice decision delegated at Task 08 gate, 64-bit Python only if
R1 failed) and Gemini live API use with key in `.env` (verified valid; **key value never printed/recorded in any
doc**). **Release condition unchanged:** DOCX one-page **UNVERIFIED** until host installs LibreOffice — do not
claim verified DOCX (see ⚠ caveats at top of this section).

### Release caveats / open risks (FINAL 2026-12-14 — project complete, conditionally release-ready)

| # | Blocker / risk | Affects | Gate & mitigation | Status |
|---|---|---|---|---|
| R1 | Python 3.10.11 **32-bit** — plain `pip install -r requirements.txt` fails at `greenlet` on this machine (`requirements.txt` R1 note; ARCH ADR-009) | Setup on this host (Tasks 02+ done under workaround) | Workaround as documented in `requirements.txt`: install SQLAlchemy with `--no-deps` (sync-only use; greenlet only needed by SQLAlchemy asyncio, unused); all other deps incl. PyMuPDF win32 installed/import-verified. 64-bit Python resolves plain install normally. | **Caveat stands (workaround documented & proven) — 64-bit Python resolves; not a release blocker on this host.** |
| R2 | **LibreOffice absent** — DOCX→PDF render / DOCX page-count unavailable (`ARCHITECTURE.md` R2/ADR-005/§15.2) | DOCX verified-one-page claim (Task 08/11/12) | Fallback ReportLab PDF produced and **labelled unverified** (`PAGE_COUNT_UNVERIFIED`, §9.6 `allow_unverified` gate); health reports `libreoffice_available: false`. Discharged only when host installs LibreOffice (`soffice` on PATH or `LIBREOFFICE_PATH`) and a DOCX verifies at exactly 1 page. | **⚠ OPEN — sole release condition. DOCX one-page UNVERIFIED; never claim verified.** |
| — | **Live Gemini latency 54s–1.9min/turn**; quota/upstream errors possible (ARCH §15.2) | Task 06 live chat experience | Errors mapped to §9.7 codes, no crash, state intact; deterministic paths (parsing/matching/generation) unaffected and keyless. Key in `.env` only (value never recorded in docs). | **Caveat stands — expect slow live turns; no latency SLA claimed.** |
| — | **C: drive critically low** | Workspace/artefacts | Work on D: (`D:\agentic project`); Playwright artefacts directed to D: in `tests/playwright.config.ts`. | **Caveat stands — use D: only.** |

---

## Phase 0 — Workspace & Environment Verification ✅ (done, this step)

- **Objective:** Know exactly what exists before designing/building.
- **Files created:** `ARCHITECTURE.md`, `DEVELOPMENT_PLAN.md` (this step only).
- **Dependencies:** none installed.
- **Tasks:** inspected workspace (empty skeleton from prior scaffolding step — all `.py` files 0 bytes);
  recorded versions — Python 3.10.11 **32-bit**, Node v22.23.0, npm 10.9.8, git 2.50.0;
  confirmed LibreOffice absent; confirmed only `pytest`/`SQLAlchemy` preinstalled globally.
- **Expected output:** the inspection table in `ARCHITECTURE.md` §1.
- **Testing:** n/a (read-only checks).
- **Completion criteria:** ✅ environment facts recorded; risks R1 (32-bit Python) and R2 (no LibreOffice) flagged for approval-time decisions.

## Phase 1 — Project Setup (skeleton becomes runnable "hello world", still no features)

- **Objective:** A FastAPI app that boots and a Vite React app that serves, wired to each other — nothing more.
- **Files to create/adjust:**
  - `backend/main.py` (app factory, `/api/v1` router mounting, health route), `backend/config.py` (env-driven settings), `backend/models/database.py` (engine/session boilerplate), `backend/utils/errors.py`
  - `frontend/package.json`, `vite.config.ts`, `tsconfig.json`, `tailwind.config.js`, `index.html`, `src/main.tsx`, `src/App.tsx` (minimal shell), `src/services/api.ts`
  - `.env.example` (extend: `GEMINI_API_KEY`, `DATABASE_URL`, `MAX_UPLOAD_MB`, `FRONTEND_ORIGIN`)
  - Move empty `frontend/components|pages|assets` under `frontend/src/` (placeholders only — no loss)
- **Dependencies:** `fastapi`, `uvicorn`, `pydantic`, `python-multipart`, `sqlalchemy` (pin versions); frontend: `react`, `react-dom`, `typescript`, `vite`, `tailwindcss`
- **Implementation tasks:** create venv (verify PyMuPDF-class wheels import on this Python — R1 check);
  `/health` endpoint; CORS restricted to frontend origin; typed error handler returning user-safe JSON;
  frontend shows backend health status (proves wiring). No resume/chat logic of any kind.
- **Expected output:** `uvicorn backend.main:app` serves `GET /api/v1/health → {"status":"ok"}`; frontend dev server renders the shell with a live health indicator.
- **Testing:** smoke test for `/health`; startup import test in CI-less local run.
- **Completion criteria:** both servers run; health round-trip works browser→API; R1 resolved or escalated to user (install 64-bit Python decision).

## Phase 2 — Resume Upload & Parsing (no AI)

- **Objective:** Upload PDF/DOCX, validate, extract text + layout, produce `ParsedResume`, display it.
- **Files to create:**
  - `backend/services/resume_parser.py`, `backend/document_engine/pdf_editor.py` (span extraction half only), `backend/document_engine/layout_preserver.py` (style/geometry capture)
  - `backend/models/schemas.py` (`ParsedResume` + layout metadata), `backend/models/orm_models.py` (Project, Document, ResumeVersion v1)
  - `backend/routes/projects.py`, `backend/routes/documents.py`, `backend/utils/file_storage.py` (UUID names, MIME+magic+size validation, per-project dirs)
  - `tests/fixtures/` sample resumes (simple, table-based, two-column); `tests/test_resume_parser.py`
  - Frontend: upload dropzone + parsed-content view (read-only list of extracted sections)
- **Dependencies:** `python-docx`, `PyMuPDF`, `pdfplumber`
- **Implementation tasks:** PDF extraction via PyMuPDF span dicts (font/size/flags/bbox) + pdfplumber cross-check; DOCX extraction via python-docx paragraphs/tables recording paragraph & run indices; section classifier (headings by keyword + font heuristics); scanned/empty PDF → clear error; corrupt file → typed error, app keeps running.
- **Expected output:** upload a resume → API returns structured `ParsedResume` JSON + section list in UI; original file stored untouched under `storage/uploads/<project_id>/`.
- **Testing:** fixture-based parser tests (text + section assertions per layout); upload-validation tests (bad extension, >size, corrupted file); empty/scanned PDF rejection test.
- **Completion criteria:** all 3 fixture layouts parse to correct sections; invalid uploads rejected with safe messages; no file ever executed or path-traversed.

## Phase 3 — Job Description Analysis & Resume Matching (deterministic, no AI)

- **Objective:** JD in (paste/upload), compatibility report out — fully offline-testable.
- **Files to create:**
  - `backend/services/jd_parser.py` (text/TXT/PDF/DOCX → `ParsedJD`; built-in skills lexicon for required/preferred extraction)
  - `backend/services/resume_analyzer.py` (matched/missing skills, relevant projects, suggestions, heuristic score with itemised explanation)
  - `backend/routes/analysis.py`; frontend: JD panel (textarea + file), Analysis panel (score breakdown, skill chips)
  - `tests/test_resume_analyzer.py`; JD fixture files
- **Dependencies:** none new.
- **Implementation tasks:** reuse Phase 2 text extraction for JD files; normalise skill aliases (e.g. "ML"→"Machine Learning"); weighted coverage scoring (required > preferred > keyword presence); every score component returned with its reason — transparency by construction; label the score "compatibility estimate", never "ATS score".
- **Expected output:** resume + JD → `AnalysisReport` JSON rendered in the analysis panel.
- **Testing:** known-answer fixtures (crafted resume/JD pairs with expected matched/missing sets and score ranges); alias-normalisation tests; missing-JD error path.
- **Completion criteria:** deterministic reports match fixtures; identical inputs → identical outputs; works with no API key and no network.

## Phase 4 — Gemini Service & Conversational Agent (mocked first, live second)

- **Objective:** Chat that remembers the session and returns validated `EditPlan`s — without yet writing documents.
- **Files to create:**
  - `backend/services/gemini_service.py` (sole Gemini client owner: structured-JSON call, SSE streaming, timeout, one schema-repair retry; injectable client interface for tests)
  - `backend/agents/conversation_agent.py` (context assembly from DB per ARCHITECTURE §6.4; intent handling incl. "generate final resume"; clarifying questions)
  - `backend/models/schemas.py` additions (`EditPlan`, message DTOs); ORM: Message table
  - `backend/routes/chat.py` (POST message → SSE stream: reply tokens, then final `EditPlan` payload)
  - `tests/test_gemini_service.py` (fake client: schema validation, retry, timeout/error mapping — **no key needed**)
  - Frontend: chat panel (history, input, streaming render, proposed-change cards with rationale)
- **Dependencies:** `google-generativeai` (exact client confirmed against current Google SDK at implementation time)
- **Implementation tasks:** anti-invention system prompt (use only supplied/source facts); factual guardrail checker (new numbers/dates/titles in `new_text` must exist in source or be flagged); edit proposals displayed for user review — **not yet applied to any document** (Phase 5); graceful quota/network errors.
- **Expected output:** user can chat about their resume+JD in context; agent explains improvement areas and proposes section edits as reviewable cards.
- **Testing:** mocked-Gemini unit tests incl. malformed-JSON repair and guardrail rejection of an invented achievement; manual live test only if user provides a key in `.env`.
- **Completion criteria:** conversation persists across server restart (DB-backed); a deliberately hallucinating mock response is blocked by guardrails; zero Gemini calls originate from frontend code.

## Phase 5 — Document Editing Engine (formatting preservation)

- **Objective:** Apply approved `EditPlan`s to the real document — original DOCX in place; PDF via faithful reconstruction.
- **Files to create:**
  - `backend/document_engine/docx_editor.py` (run-preserving replacement in paragraphs/table cells; header/footer paragraphs included)
  - `backend/document_engine/pdf_editor.py` (completion: layout reconstruction into DOCX mirroring captured fonts/sizes/alignment/margins — `layout_preserver.py` replay)
  - `tests/test_docx_editor.py`; formatting-diff fixtures (before/after style assertions)
  - Frontend: preview pane showing the updated resume (rendered PDF, Phase 6 pipeline may initially be the LibreOffice/ReportLab render — see Phase 6)
- **Dependencies:** none new (ReportLab only if reconstruction render path is chosen in Phase 6).
- **Implementation tasks:** edits applied to a *copy* (original immutable); only targeted runs/cells change; text-box content detected at parse time → explicit limitation notice instead of silent failure; each applied plan bumps `ResumeVersion` with its `EditPlan` history; analyzer optionally re-run to show score delta.
- **Expected output:** approve an edit card → document preview reflects it with original styling intact; version history listed.
- **Testing:** style-preservation tests (fonts/bold/alignment/margins equal before/after except edited text); table-cell edit test; two-column PDF fixture reconstruction sanity (section order, no lost text).
- **Completion criteria:** DOCX fixture keeps identical styles outside edited runs; PDF fixture reconstructs with no missing sections; user is told plainly when exact preservation is impossible (AGENTS.md §3A).

## Phase 6 — One-Page Generation, Validation & Downloads

- **Objective:** Versioned one-page DOCX + PDF downloads, honestly validated.
- **Files to create:**
  - `backend/services/document_generator.py` (orchestration + optimisation loop per ARCHITECTURE §6.3)
  - `backend/document_engine/document_validator.py` (PDF page count via PyMuPDF; DOCX page count via LibreOffice render if present; readability floors; DOCX≡PDF text equivalence)
  - `backend/routes/generation.py` (generate → validate → signed short-lived download tokens; preview endpoint serves the validated PDF)
  - `tests/test_document_generation.py`, `tests/test_one_page_validation.py`
- **Dependencies:** system: LibreOffice headless (**user decision required** — not installed, R2); `reportlab` (fallback PDF path + PDF-input reconstruction render)
- **Implementation tasks:** render candidate → measure → optimise (spacing → margins → Gemini word-budget rewrite of low-priority bullets → ask user) with hard readability floors (body ≥ 9.5 pt); if LibreOffice absent, DOCX page-count explicitly reported as "unverified" in API/UI — never faked; downloads blocked until validation passes or user explicitly accepts an unverified/overflow state via the ask-user flow.
- **Expected output:** "Generate final resume" → exactly-one-page PDF + DOCX (validated) with download buttons; overflow case → specific ask-user prompt naming the longest sections.
- **Testing:** one-page tests with deliberately oversized fixture (assert optimiser path + ask-user path, assert font floor respected); equivalence test (extracted text of PDF == DOCX); corrupted-output handling.
- **Completion criteria:** both formats exactly 1 page on all fixtures; no silent font-shrink below floor; no silent content deletion; unverified-DOCX state (if LO absent) is visibly labelled.

## Phase 7 — UI Completion & Mobile Responsiveness

- **Objective:** Polish the workspace to the AGENTS.md §8 spec: dashboard, panels, chat, previews, downloads — responsive.
- **Files to create:** frontend `pages/Dashboard.tsx`, `pages/Workspace.tsx`; components: `UploadDropzone`, `ChatPanel`, `AnalysisPanel`, `JdPanel`, `PreviewPane`, `DownloadBar`, `EditProposalCard`; route wiring in `App.tsx`.
- **Dependencies:** frontend only (e.g. `react-pdf` if chosen over native viewer iframe — decision at phase start).
- **Implementation tasks:** recent-projects list (from API); all panels functional against real endpoints (no fake buttons — AGENTS.md §14.12); mobile layout (panels stack, chat stays usable); loading/empty/error states everywhere; accessibility basics (labels, focus, contrast).
- **Expected output:** full user journey in browser: upload → JD → analyse → chat-edit → generate → download, on desktop and mobile widths.
- **Testing:** manual journey script per viewport; API-contract check that every button hits a real endpoint.
- **Completion criteria:** end-to-end journey passes on desktop + mobile emulation; zero placeholder/dead controls.

## Phase 8 — Hardening, E2E Tests & Deployment Docs

- **Objective:** Prove the whole pipeline, then hand over.
- **Files to create:** `tests/test_e2e_journey.py` (API-level: upload→parse→JD→analyse→mocked-chat edit→generate→1-page assert→download bytes); deployment section in `README.md` (venv setup, `.env`, LibreOffice install note, run commands); optional `.gitignore` audit.
- **Dependencies:** none new.
- **Implementation tasks:** test with ≥3 additional real-world-style resume templates; error-path sweep (quota exceeded, corrupt files, LO missing, oversized content); orphan temp-file cleanup job; final security pass (key never in frontend bundle, upload limits, token expiry).
- **Expected output:** green test suite; README runbook; known-limitations list surfaced in UI/docs.
- **Testing:** full `pytest` run + E2E journey + manual UAT checklist.
- **Completion criteria:** all tests pass; generated PDF/DOCX verified one-page on every fixture; README accurately reproduces a working setup from scratch.

---

## Cross-phase notes

- **Order is deliberate:** deterministic parsing/matching (Phases 2–3) before any Gemini dependency (Phase 4),
  document writing (Phase 5) before generation polish (Phase 6), backend complete before UI completion (Phase 7).
- **Decisions needed from the user at approval time:** (1) 64-bit Python install if R1 blocks Phase 1;
  (2) LibreOffice install for Phase 6 (or accept the labelled "unverified DOCX page count" fallback);
  (3) a Gemini API key (only required from Phase 4's live test onward — mocked tests need none).
- **Explicitly not in any phase yet:** accounts/auth, cloud hosting, OCR, Android client (API stays ready).
