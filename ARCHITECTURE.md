# AI Resume Architect — Architecture Document

**Role:** Lead Software Architect
**Status:** Milestone 1 / Task 01 architecture finalized 2026-12-14 — API contract in §9 is **locked for Task 02** (see §13 for the small number of non-blocking user gates). Design only: no application code written by the architect, no packages installed, no backend/frontend/tests files edited in this task.
**Source of truth:** `AGENTS.md`
**Companions:** `DEVELOPMENT_PLAN.md` (project-manager owned; architecture-recommended plan changes are listed in §13.3, not edited here)
**Final deviation update (Task 12, 2026-12-14):** Implementation Stages 01–11 are complete and QA-verified (evidence summarised in §15). §9 below remains the historical locked contract as written for Task 02, with only the additive amendments recorded in §9.2 (#28–#29), §9.7, and §14; ADR-009 (§12) records the dependency decisions as implemented; §15 records status, known limitations, Android readiness, and the final architecture verdict. This update edits `ARCHITECTURE.md` only and changes no locked §9 meaning beyond those explicit amendments.

---

## 1. Workspace Inspection (Task 1)

Inspected 2026-12-14. Nothing was deleted or overwritten.

| Item | Finding |
|---|---|
| Workspace | `C:\Users\Jayasri t\agentic project` — not a git repository |
| Python | 3.10.11 (32-bit, `...\Python310-32\python.exe`) — see Risk R1 |
| Node.js / npm | v22.23.0 / 10.9.8 |
| Git | 2.50.0.windows.1 |
| LibreOffice (`soffice`) | **Not found** on PATH — see Risk R2 |
| Installed Python packages (relevant) | `pytest 7.4.0`, `SQLAlchemy 1.4.39` (global install only) |
| Not installed | fastapi, uvicorn, pydantic, python-docx, PyMuPDF, pdfplumber, reportlab, google-generativeai, python-multipart |

Existing files/folders (created in a prior scaffolding step, all `.py` files are 0 bytes — empty placeholders, no logic to preserve):

```
AGENTS.md            (13,983 bytes — the specification)
README.md            (229 bytes)
requirements.txt     (185 bytes — planned deps listed, none installed)
.env.example         (98 bytes — GEMINI_API_KEY placeholder)
.gitignore
backend/             main.py, config.py, agents/, services/, document_engine/,
                     models/, routes/, utils/   (all files empty)
frontend/            src/, components/, pages/, assets/   (only .gitkeep files)
tests/               test_resume_parser.py, test_gemini_service.py,
                     test_document_generation.py, test_one_page_validation.py (all empty)
storage/             uploads/, generated/   (only .gitkeep files)
```

`ARCHITECTURE.md` and `DEVELOPMENT_PLAN.md` did not previously exist; creating them overwrites nothing.

### 1.1 Milestone 1 re-inspection (Task 01, 2026-12-14)

Re-inspected before locking the contract. The workspace is still the empty skeleton above — every backend `.py` file is 0 bytes, frontend folders contain only `.gitkeep`, `tests/` holds its four original empty test files, and `storage/uploads|generated/` hold only `.gitkeep`. Nothing has been implemented since the first inspection. Verified environment facts for this task: **Python 3.10.11 32-bit, Node v22.23.0, no backend packages installed, LibreOffice NOT installed, no Gemini API key configured.** Implications and gates are recorded in §7 (R1/R2/R5) and §13.

Actual-vs-target mismatches found (target = §3; none is a reason to change the target):

| # | Actual today | Target (§3) | Resolution |
|---|---|---|---|
| M1 | `frontend/components/`, `frontend/pages/`, `frontend/assets/` sit **beside** `frontend/src/` (each only `.gitkeep`) | All three **under** `frontend/src/` (Vite convention) | Confirmed: target stands. Move is a Phase 1 setup task for the frontend-developer (placeholders only, no loss), exactly as `DEVELOPMENT_PLAN.md` Phase 1 already proposes. Until then the §3 tree describes the post-move end state, not today's disk layout. |
| M2 | `backend/agents/` also contains empty `resume_agent.py` and `job_matching_agent.py` from the AGENTS.md §10 skeleton | Only `conversation_agent.py` (ADR-001, §12) | Confirmed: the two extra files contradict the locked one-agent decision and must not be built on. They are empty, so a Phase 1 cleanup task (backend-developer, PM-scheduled) should delete them; no behaviour is lost. |
| M3 | `backend/models/` and `backend/routes/` and `backend/utils/` contain only `__init__.py` | `schemas.py` / `orm_models.py` / `database.py`; five route modules; `file_storage.py` / `errors.py` | Expected: phased creation per `DEVELOPMENT_PLAN.md` Phases 1–6. §9/§10 define exactly what those files must contain. |
| M4 | `frontend/` has no `package.json`, Vite/TS/Tailwind config, or sources yet | Same, created in Phase 1 | Expected; frontend-developer owns it. Node v22.23.0 is suitable for current Vite. |
| M5 | `tests/` lacks `test_resume_analyzer.py`, `test_docx_editor.py`, `fixtures/` | Added in Phases 2/3/5 | Expected phased additions; QA owns `tests/**`. |
| M6 | `.env.example` lists only `GEMINI_API_KEY`; `.gitignore` ignores `storage/uploads/*` and `storage/generated/*` but not a future DB file under `storage/` | Env names locked in §10.4; DB file git-ignored | Phase 1 (backend-developer) extends `.env.example` and should add `storage/*.db` to `.gitignore`. |
| M7 | Workspace is not a git repository | — | Noted only; initialising git is a user/PM decision, not an architecture blocker. |

---

## 2. System Overview (Task 2)

AI Resume Architect is a **Gemini-powered conversational resume-editing agent**, not a template generator.
The user uploads an existing resume (preserving its design), optionally supplies a job description (JD),
chats with the AI to tailor content, and downloads a validated **one-page** PDF + DOCX.

### 2.1 Design principles

1. **Deterministic first, LLM second.** Parsing, file handling, scoring arithmetic, page counting, and
   document writing are ordinary code — testable without an API key. Gemini is used only where language
   understanding/generation is required (JD interpretation, rewrites, conversational replies).
2. **The original document is a first-class artifact.** For DOCX input the uploaded file itself is the
   editing foundation; for PDF input we reconstruct layout from extracted span geometry.
3. **No invented facts.** Every AI-proposed edit is validated against facts present in the source resume
   (AGENTS.md §5). Post-checks compare numbers/dates/proper nouns before/after.
4. **One-page is a verified invariant, not a hope.** Output is only offered for download after page-count
   validation (PDF: `len(PyMuPDF doc)`; DOCX: rendered via LibreOffice). If it cannot fit readably, the
   system asks the user what to shorten (AGENTS.md §3B) instead of silently shrinking fonts or deleting content.
5. **API-first, mobile-ready.** A versioned REST/JSON API (`/api/v1`) with OpenAPI schema, so a future
   Android client consumes the same contract as the React web app (AGENTS.md §11).
6. **Privacy by default.** Uploaded personal documents live in per-project local storage, are never sent
   anywhere except the Gemini API for the analysis the user requested, and temp files are cleaned up (§9).

### 2.2 Component map

```
┌────────────────────────────── React + TypeScript + Tailwind (Vite) ──────────────────────────────┐
│  Dashboard │ Resume Workspace (preview | JD panel | analysis panel | chat panel) │ Downloads    │
└───────────────────────────────────┬──────────────────────────────────────────────────────────────┘
                             REST/JSON + SSE (chat streaming), multipart uploads
┌───────────────────────────────────┴────────── FastAPI backend (/api/v1) ────────────────────────┐
│  routes/        projects · documents · jd · chat · generation · downloads                       │
│  agents/        conversation_agent  (the ONLY LLM-driven agent; orchestrator, see §4)            │
│  services/      gemini_service · resume_parser · jd_parser · resume_analyzer · document_generator│
│  document_engine/ docx_editor · pdf_editor · layout_preserver · document_validator                │
│  models/        Pydantic schemas (API + structured resume/JD/analysis) · SQLAlchemy ORM · DB      │
│  utils/         file_storage (validated, UUID-named) · errors · logging                           │
└──────────┬──────────────────────────────────────────────┬───────────────────────────────────────┘
      Google Gemini API (server-side only)          SQLite (v1) ──► PostgreSQL later
      LibreOffice headless (DOCX→PDF render/page-count, if available)
```

### 2.3 Core flow

1. **Upload** resume (PDF/DOCX) → validation (extension, MIME, magic bytes, size) → stored under
   `storage/uploads/<project_id>/` with a server-generated UUID filename.
2. **Parse** → `ParsedResume` structured model: personal info, summary, skills, education, experience,
   internships, projects, certifications, achievements, publications — plus layout metadata
   (per-section source location: PDF page/span rects, or DOCX paragraph/table indices) so edits can be
   applied back to the original file.
3. **JD** supplied as text or file → `ParsedJD`: required/preferred skills, experience level,
   responsibilities, qualifications, keywords.
4. **Match** → compatibility report (§5.3): matched skills, missing skills, relevant projects,
   improvement suggestions. Score is our own transparent heuristic, labelled as such — never an "ATS score".
5. **Converse** → user instructs the agent ("emphasise Python and SQL", "improve project descriptions").
   The agent returns a reply **and** a structured `EditPlan` (JSON, Pydantic-validated): target section,
   replacement text, rationale. Factual guardrails check the plan before anything is applied.
6. **Apply** → `document_engine` writes edits into the original DOCX (run-preserving) or into the
   reconstructed document (PDF input). Each accepted edit creates a new resume version.
7. **Generate** → DOCX + PDF rendered from the same finalized version; `document_validator` verifies
   both are exactly one page and readable. Download links issued only on success.

---

## 3. Project Structure (Task 3)

Refines the AGENTS.md §10 skeleton. Existing empty folders/files are reused; two adjustments are proposed
for Phase 1 (both involve only empty placeholders, so nothing is lost):

- `frontend/components|pages|assets` move **under** `frontend/src/` (Vite convention). **Confirmed against today's disk (M1, §1.1): they still sit beside `src/`; the tree below is the end state after the Phase 1 move of empty placeholders.**
- `backend/models/` holds both Pydantic schemas and the SQLAlchemy layer, avoiding a separate `database/` package.
- Two adjustments confirmed at Task 01 re-inspection: (a) `backend/agents/resume_agent.py` and `job_matching_agent.py` (empty skeleton files) are **not** part of the target — only `conversation_agent.py` exists in the end state (M2); (b) downloads/preview live in `routes/generation.py`, not a separate downloads router — §2.2's "downloads" is folded into generation (see §9).

```
ai-resume-architect/                      # workspace root
├── AGENTS.md
├── ARCHITECTURE.md                       # this document
├── DEVELOPMENT_PLAN.md
├── README.md
├── requirements.txt
├── .env.example                          # GEMINI_API_KEY=... (never commit real .env)
├── .gitignore
│
├── backend/
│   ├── main.py                           # FastAPI app factory, router mounting, error handlers
│   ├── config.py                         # settings from env (pydantic-settings style), no hardcoded secrets
│   ├── agents/
│   │   ├── __init__.py
│   │   └── conversation_agent.py         # §4 — the single LLM orchestrator
│   ├── services/
│   │   ├── __init__.py
│   │   ├── gemini_service.py             # sole owner of the Google Gemini client; structured-JSON calls; streaming
│   │   ├── resume_parser.py              # PDF/DOCX → ParsedResume (+ layout metadata)
│   │   ├── jd_parser.py                  # text/file → ParsedJD (deterministic extraction + optional Gemini enrichment)
│   │   ├── resume_analyzer.py            # resume⇄JD matching, skill gaps, heuristic compatibility score
│   │   └── document_generator.py         # orchestrates versions → DOCX + PDF, one-page loop (§6.3)
│   ├── document_engine/
│   │   ├── __init__.py
│   │   ├── docx_editor.py                # in-place run-preserving edits on a copy of the original DOCX
│   │   ├── pdf_editor.py                 # PDF span extraction; reconstruction; (limited) in-place text replacement
│   │   ├── layout_preserver.py           # style/geometry capture & replay helpers shared by both editors
│   │   └── document_validator.py         # page count, overflow, readability floors, font/spacing sanity
│   ├── models/
│   │   ├── __init__.py
│   │   ├── schemas.py                    # Pydantic: ParsedResume, ParsedJD, AnalysisReport, EditPlan, API DTOs
│   │   ├── orm_models.py                 # SQLAlchemy: Project, Document, Message, ResumeVersion, GeneratedFile
│   │   └── database.py                   # engine/session (SQLite v1 → PostgreSQL via DATABASE_URL)
│   ├── routes/
│   │   ├── __init__.py
│   │   ├── projects.py                   # create/list/get project (session aggregate)
│   │   ├── documents.py                  # upload resume, upload JD, list, delete, preview
│   │   ├── analysis.py                   # run analysis, fetch latest report
│   │   ├── chat.py                       # send message (SSE stream), conversation history
│   │   └── generation.py                 # generate PDF/DOCX, validate, download
│   └── utils/
│       ├── __init__.py
│       ├── file_storage.py               # safe upload validation + UUID paths + cleanup
│       └── errors.py                     # typed AppError hierarchy → HTTP mapping, user-safe messages
│
├── frontend/
│   ├── package.json  vite.config.ts  tsconfig.json  tailwind.config.js  index.html
│   └── src/
│       ├── main.tsx  App.tsx  index.css
│       ├── types/                        # TS mirrors of backend schemas
│       ├── services/api.ts               # typed REST client (+ SSE reader for chat)
│       ├── components/                   # ChatPanel, UploadDropzone, AnalysisPanel, JdPanel, DownloadBar, ...
│       ├── pages/                        # Dashboard, Workspace
│       └── assets/
│
├── tests/
│   ├── test_resume_parser.py
│   ├── test_gemini_service.py            # mocked Gemini client — no key/network needed
│   ├── test_document_generation.py
│   ├── test_one_page_validation.py
│   ├── test_resume_analyzer.py           # added by plan §Phase 3
│   ├── test_docx_editor.py               # added by plan §Phase 5
│   └── fixtures/                         # sample resumes/JDs (multiple layouts, incl. 2-column & table)
│
└── storage/                              # git-ignored except .gitkeep
    ├── uploads/<project_id>/             # originals, never mutated
    └── generated/<project_id>/           # versioned outputs
```

---

## 4. Agent Architecture (Task 4)

### Decision: one LLM agent + modular deterministic services. No multi-agent framework.

A multi-agent setup (separate autonomous agents messaging each other) is **rejected for v1**: parsing,
matching arithmetic, document writing, and page validation are deterministic pipelines with known
inputs/outputs. Wrapping them as autonomous LLM agents would add cost, latency, nondeterminism, and
debugging difficulty without improving quality. Instead:

- **`Conversation Agent` is the only true agent.** It holds conversation context, interprets free-text
  instructions, decides *what* to change, and emits a validated `EditPlan`. It delegates everything else.
- Everything else is a **service** with a pure, testable interface (`input → output`, no hidden state).
  The six names from the brief map as follows:

| # | Brief name | Implemented as | Type | Responsibilities | Gemini? |
|---|---|---|---|---|---|
| 1 | Resume Parser Agent | `services/resume_parser.py` (+ `pdf_editor` span extraction) | Service | Extract text + layout metadata from PDF/DOCX; build `ParsedResume`; locate each section's source position for later editing | No (deterministic; optional Gemini pass only to *classify* ambiguous section boundaries — Phase 4, behind a flag) |
| 2 | Job Description Analyzer Agent | `services/jd_parser.py` | Service | Extract JD text from paste/TXT/PDF/DOCX; pull required vs preferred skills, experience, qualifications, keywords into `ParsedJD` | Optional enrichment only; deterministic keyword/skill lexicon first (testable offline) |
| 3 | Resume Matching Agent | `services/resume_analyzer.py` | Service | Compare `ParsedResume`×`ParsedJD`: matched/missing skills, relevant projects, suggestions; heuristic compatibility score with explanation | No — transparent arithmetic; Gemini may *word* the suggestions (Phase 4), never compute the score |
| 4 | Conversational Resume Editor Agent | `agents/conversation_agent.py` | **Agent** | Owns chat turn: context assembly (§6.4) → Gemini structured reply + `EditPlan` → factual validation → apply via document engine → explain changes, ask clarifying questions, handle "generate final resume" intent | Yes — via `gemini_service` only |
| 5 | Document Generation Agent | `services/document_generator.py` + `document_engine/` | Service | Turn the accepted resume version into DOCX (preferred: edit original) and PDF (LibreOffice render preferred; ReportLab reconstruction fallback); run one-page optimisation loop | No |
| 6 | Quality Validation Agent | `document_engine/document_validator.py` + factual checks in `conversation_agent` | Service | Page-count == 1 (both formats), overflow/readability checks, "no invented facts" diff checks (new numbers/dates/titles vs source), DOCX≡PDF content equivalence | No |

### Communication flow

```
Route ─► ConversationAgent ─► GeminiService ─► (Gemini API, structured JSON)
              │  EditPlan (validated by schemas.py + factual guardrails)
              ├─► ResumeAnalyzer (re-score after edits, on request)
              ├─► DocumentGenerator ─► DocxEditor/PdfEditor ─► (files in storage/generated)
              └─► DocumentValidator ─► ok → download tokens | overflow → optimisation loop → ask user
Parsers/analyzer are called directly by routes; only the chat path goes through the agent.
```

---

## 5. Key Data Models

### 5.1 `ParsedResume` (Pydantic, stored as JSON per version)
Personal info · summary · skills (grouped) · education[] · experience[] · internships[] · projects[] ·
certifications[] · achievements[] · publications[] · **plus** `layout` metadata per section
(DOCX: paragraph/cell indices + run styles; PDF: page no., bounding rects, font name/size per span).

### 5.2 `ParsedJD`
Title · required_skills[] · preferred_skills[] · experience_requirements · responsibilities[] ·
qualifications[] · keywords[] · raw_text.

### 5.3 `AnalysisReport`
`compatibility_score` (0–100, heuristic: weighted required-skill coverage + keyword coverage +
experience-signal presence; weights in code, fully explainable) · matched_skills · missing_skills ·
relevant_projects · suggestions[] · `is_official_ats_score: false` (always).

### 5.4 `EditPlan` (the agent's only way to change the resume)
`{ section, action: replace|append|reorder_emphasis, new_text, rationale, facts_used[] }[]` —
rejected in whole or part if it introduces facts absent from the source (checked deterministically).

### 5.5 Persistence (SQLite v1)
`projects` (session aggregate) · `documents` (originals + JD files) · `messages` (chat history) ·
`resume_versions` (ParsedResume JSON + source-file reference + edit history) · `generated_files`
(path, format, page_count, validation result). `DATABASE_URL` env var allows PostgreSQL later with no
code change (SQLAlchemy). Conversation memory is rebuilt from DB rows each turn (§6.4) — no dependence
on a live Gemini chat session surviving a restart.

---

## 6. Technical Decisions (Task 6)

### 6.1 Preserving DOCX formatting — **edit the original in place (run-preserving)**
Copy the uploaded `.docx`; with `python-docx`, replace text *inside existing runs* (keep run 1's style,
clear/merge the rest) and inside existing table cells/paragraphs. Styles, fonts, margins, tables,
headers/footers, and section geometry are therefore inherited untouched. Only targeted paragraphs change.
Known limits (documented to the user, per AGENTS.md §3A): text **inside text boxes/shapes and some
field codes is not reachable via python-docx** — fallback is direct `document.xml` editing (Phase 5 stretch
goal) or reconstruction; complex SmartArt/embedded objects are preserved but not editable.

### 6.2 Reconstructing PDF layouts — **extract geometry, rebuild a faithful DOCX; PDF is a render**
PyMuPDF span dicts give font name/size/flags/bbox per text run; pdfplumber cross-checks word geometry.
Layout inference: column split by x-coordinate clustering, heading detection by font size/bold,
bullet detection by glyph/indent. We rebuild a DOCX mirroring fonts, sizes, alignment, margins, and
order, then the deliverable PDF is rendered from that DOCX. In-place PDF text replacement
(redact + insert) is retained only for short, length-compatible edits, because replacement text with
different metrics overflows unpredictably. **Honest limitation:** pixel-identical reconstruction of
arbitrary PDFs (icons, photos, complex graphics, scanned images) is not achievable; the UI states when
reconstruction is approximate, and scanned/image-only PDFs are rejected with a clear message (OCR is out of scope for v1).

### 6.3 Exactly one page — **render → measure → optimise loop, with readability floors**
1. Generate candidate; count pages (PDF: PyMuPDF; DOCX: LibreOffice-rendered PDF page count — Word and
   LibreOffice paginate *slightly* differently, noted as a known tolerance risk).
2. If > 1 page, optimise in this order: (a) tighten paragraph/line spacing within floor →
   (b) reduce margins to a sane floor (≥ ~0.4 in) → (c) ask Gemini for a *shorter rewrite of the longest
   low-priority bullets within a word budget* (facts preserved) → (d) if still overflowing, **stop and
   ask the user what to shorten** (AGENTS.md §3B).
3. Hard floors: body font never below **9.5 pt** (headings proportionally), line spacing ≥ 1.0.
   "Shrink everything" and "delete important content silently" are both forbidden paths in code.

### 6.4 Gemini conversation memory — **stateless calls, state rebuilt from our DB**
Each turn: system instruction (role + anti-invention rules) + current `ParsedResume`/`ParsedJD`/
`AnalysisReport` JSON + last *N* messages from SQLite → Gemini (`google-generativeai`, key server-side
only) → structured JSON (`response_mime_type="application/json"`, Pydantic-validated, one repair-retry).
Chat replies stream to the browser via **SSE**; the `EditPlan` arrives as the final structured payload.
This survives restarts, is unit-testable with a fake client, and keeps the user from repeating context.

### 6.5 Secure file storage
Server-generated UUID filenames under `storage/<kind>/<project_id>/`; validation = extension allowlist
+ MIME + magic-byte sniffing + 10 MB cap (tunable in `config.py`); path traversal impossible (user input
never becomes a path); files never executed; downloads via short-lived per-file tokens; one-click project
delete + background cleanup of orphaned temp files; `.env` git-ignored; CORS locked to the dev/prod
frontend origin; errors returned as user-safe messages (typed `AppError` hierarchy), stack traces logged server-side only.

### 6.6 Frontend ⇄ backend
FastAPI REST under `/api/v1` (OpenAPI docs for free) + SSE for chat streaming (one-way server→client
stream; WebSockets unnecessary complexity for v1). Uploads = multipart. Preview = the validated
generated PDF served inline (browser PDF viewer / react-pdf), so preview and download are provably the
same artifact. Frontend is a thin typed client (`services/api.ts`); **no business logic duplicated in TS**
beyond display formatting.

### 6.7 Future Android integration
API-first and stateless (all session state server-side, keyed by `project_id`); versioned routes;
auth-ready (no auth in v1 for local use, but `user_id` column reserved in ORM so accounts can be added
without schema surgery); no HTML scraping or cookie-session assumptions anywhere in the contract.

---

## 7. Risks & Feasibility Notes

| # | Risk | Impact / Mitigation |
|---|---|---|
| R1 | Python 3.10 **32-bit** on this machine; several wheels (PyMuPDF etc.) are safest on 64-bit 3.11/3.12 | Phase 1 creates a venv and verifies imports; if 32-bit blocks a wheel, decision point: install 64-bit Python (user approval needed — installs are out of scope until then) |
| R2 | LibreOffice **not installed** → DOCX→PDF render and DOCX page-count unavailable | Phase 6 detects `soffice` at startup; without it: PDF via ReportLab reconstruction, DOCX page-count marked "unverified — rendered check unavailable" in UI (never silently claimed). Installing LibreOffice is a Phase 6 decision for the user |
| R3 | DOCX text boxes/SmartArt not editable via python-docx | Detect-and-warn during parse; XML-level fallback assessed in Phase 5 |
| R4 | Two-column / heavily designed PDF resumes reconstruct approximately | Geometry-based rebuild + explicit UI notice; tested against ≥3 fixture layouts incl. 2-column |
| R5 | Gemini quota/cost/latency; structured output occasionally malformed | All Gemini access behind `gemini_service` with timeout, one schema-repair retry, graceful user-facing error; deterministic fallbacks for JD analysis/matching so the app works keyless (except chat/edits) |
| R6 | Word vs LibreOffice pagination differences | One-page check targets the rendered PDF; keep a small safety margin (aim ≤ ~97% page fill) in the optimiser |

## 8. Out of Scope for v1
OCR for scanned resumes · user accounts/auth · cloud storage · cover letters · LinkedIn import ·
multi-agent framework · native Android app (API is kept ready for it).

---

## 9. API Contract — LOCKED for Task 02 (Milestone 1)

This section closes the gap that blocked the backend-developer: every `/api/v1` endpoint, method, purpose, success status, and key request/response schema is fixed here before implementation. Backend (Task 02 onward) and frontend agents build against this contract only; breaking changes require a new ADR (§12) and a `/api/v2` prefix. Additive, optional response fields are allowed within v1.

### 9.1 Conventions (all endpoints)

- **Base:** `/api/v1`. Dev frontend origin is CORS-allowed via `FRONTEND_ORIGIN` (default `http://localhost:5173`); CORS credentials are **off** (no cookie auth in v1, ADR-007).
- **JSON keys are snake_case** everywhere (Pydantic field names = wire names; frontend `src/types/` and any future Android client mirror them verbatim — no camelCase transform layer).
- **IDs** are UUID strings. **Timestamps** are ISO-8601 UTC (`...Z`). Resource bodies expose their own id as `id`; foreign keys are named (`project_id`, `resume_version_id`, …).
- **Lists** use `?limit=50&offset=0` (limit default 50, max 100) and return `{ "items": [...], "total": <int>, "limit": <int>, "offset": <int> }`.
- **Errors** always use one envelope (never FastAPI's default shape, never stack traces):
  ```json
  { "error": { "code": "PROJECT_NOT_FOUND", "message": "This project does not exist.", "details": {} } }
  ```
  `details` is optional and carries only safe, user-actionable data (e.g. file-size limit, overflowing section names).
- **Unknown request fields are ignored** in v1 (forward-compatible for Android); known-field validation failures return `422 VALIDATION_ERROR`.
- **Chat is the only streaming endpoint** (SSE, §9.5). Generation is synchronous in v1 (local rendering); if a future phase needs async (`202`), that is a contract change requiring an ADR.
- **No Gemini key, internal file path, layout metadata, or token hash ever appears in any response.** Health exposes only booleans (§9.3).

### 9.2 Endpoint list (locked)

| # | Method & path | Purpose | Success | Phase |
|---|---|---|---|---|
| 1 | `GET /health` | Liveness + capability flags for honest UI states | 200 | 1 |
| 2 | `POST /projects` | Create project (session aggregate) | 201 | 1 |
| 3 | `GET /projects` | List recent projects (dashboard) | 200 | 1 |
| 4 | `GET /projects/{project_id}` | Project detail incl. active resume/JD pointers | 200 | 1 |
| 5 | `PATCH /projects/{project_id}` | Rename project | 200 | 1 |
| 6 | `DELETE /projects/{project_id}` | Delete project + its files/rows (cascade) | 204 | 1 |
| 7 | `POST /projects/{project_id}/documents/resume` | Upload resume file (multipart), parse, store original | 201 | 2 |
| 8 | `POST /projects/{project_id}/documents/jd` | Upload JD file (multipart), parse | 201 | 3 |
| 9 | `POST /projects/{project_id}/jd/text` | Submit JD as pasted text, parse | 201 | 3 |
| 10 | `GET /projects/{project_id}/documents` | List a project's documents | 200 | 2 |
| 11 | `GET /projects/{project_id}/documents/{document_id}` | One document's metadata | 200 | 2 |
| 12 | `DELETE /projects/{project_id}/documents/{document_id}` | Delete a document (and, for the active resume, its versions) | 204 | 2 |
| 13 | `GET /projects/{project_id}/resume` | Current `ParsedResume` (public view) | 200 | 2 |
| 14 | `GET /projects/{project_id}/resume/versions` | Resume version history | 200 | 5 (list shell in 2) |
| 15 | `GET /projects/{project_id}/resume/versions/{version_id}` | One version's public view | 200 | 5 |
| 16 | `POST /projects/{project_id}/analysis` | Run deterministic resume×JD matching | 201 | 3 |
| 17 | `GET /projects/{project_id}/analysis/latest` | Latest `AnalysisReport` | 200 | 3 |
| 18 | `GET /projects/{project_id}/analysis` | Analysis run history (paginated) | 200 | 3 |
| 19 | `POST /projects/{project_id}/chat/messages` | One conversational turn; JSON, or SSE with `?stream=true` | 201 / 200 (SSE) | 4 |
| 20 | `GET /projects/{project_id}/chat/messages` | Conversation history (oldest→newest within page) | 200 | 4 |
| 21 | `POST /projects/{project_id}/chat/edit-plans/{proposal_id}/apply` | Apply an approved proposal → new resume version | 201 | 5 |
| 22 | `POST /projects/{project_id}/chat/edit-plans/{proposal_id}/reject` | Reject a proposal (auditable, not a silent discard) | 200 | 5 |
| 23 | `POST /projects/{project_id}/generation` | Render + validate one-page PDF+DOCX from a version | 201 | 6 |
| 24 | `GET /projects/{project_id}/generated-files` | List generated files for the project | 200 | 6 |
| 25 | `GET /projects/{project_id}/generated-files/{file_id}` | One generated file's metadata | 200 | 6 |
| 26 | `GET /projects/{project_id}/generated-files/{file_id}/download?token=…` | Download the artifact (attachment) | 200 (file) | 6 |
| 27 | `GET /projects/{project_id}/generated-files/{file_id}/preview?token=…` | Inline preview — **PDF only**, the same validated artifact | 200 (file) | 6 |
| 28 | `GET /projects/{project_id}/jd` | **Additive companion read:** the project's active `ParsedJDResponse`; `404 JD_NOT_FOUND` if none (§9.7, §14) | 200 | 3 (additive) |
| 29 | `GET /projects/{project_id}/chat/edit-plans/{proposal_id}` | **Additive companion read:** one edit proposal in detail (shape in §14); `404 PROPOSAL_NOT_FOUND` if not in this project | 200 | 5 (additive) |

**Total: 29 operations** (the 27 locked above + the 2 additive companion reads #28–#29). No other endpoints exist in v1 beyond #1–29. In particular: no auth/accounts endpoints, no standalone downloads router (generation owns #24–27), no direct "edit text" endpoint (all edits flow through chat proposals #19–22, with #29 as its read companion), and no endpoint for semantic shortening outside chat (see ADR-004 consequences).

### 9.3 Health & projects

- `GET /health` → `{ "status": "ok", "version": "1.0.0", "gemini_configured": false, "libreoffice_available": false }`. `gemini_configured` is true iff a key is present server-side; it never returns the key or model internals. The frontend shows chat as unavailable when false instead of letting users hit failures blind (Phase 4), and shows the "DOCX page count unverified" caveat when `libreoffice_available` is false (Phase 6). This is a compatible superset of Phase 1's planned `{"status":"ok"}`.
- `POST /projects` request `{ "title"?: string (≤255) }` → `201 ProjectResponse`. `PATCH` accepts the same optional `title` only.
- `ProjectResponse`: `{ id, title, user_id: null, active_resume_document_id: uuid|null, active_jd_document_id: uuid|null, current_resume_version_id: uuid|null, created_at, updated_at }`. `user_id` is always `null` in v1 (reserved, ADR-007).

### 9.4 Documents, resume, JD, analysis

- **Uploads** are `multipart/form-data` with a single field named **`file`**. Resume: `.pdf`/`.docx` only. JD file: `.txt`/`.pdf`/`.docx`. Validation (all server-side, §6.5): extension allowlist + MIME + magic bytes + size ≤ `MAX_UPLOAD_MB` (default 10). Originals are stored immutably under `storage/uploads/<project_id>/<uuid>.<ext>`; the client filename is kept only as display metadata (`original_filename`, sanitised, never used as a path).
- `POST …/documents/resume` → `201 { "document": DocumentResponse, "resume": ParsedResumeResponse, "warnings": Warning[] }`.
- `POST …/documents/jd` → `201 { "document": DocumentResponse, "jd": ParsedJDResponse, "warnings": Warning[] }`.
- `POST …/jd/text` request `{ "title"?: string, "raw_text": string (min 1) }` → same 201 shape as JD upload (a text JD is a `documents` row with `source_type="text"`, `stored_path=null`, `raw_text` set). Uploading a new resume/JD makes it the project's active one; superseded uploads remain listed until deleted.
- `DocumentResponse`: `{ id, project_id, kind: "resume"|"jd", source_type: "upload"|"text", original_filename: string|null, media_type: string|null, extension: string|null, size_bytes: int|null, warnings: Warning[], created_at }`. `Warning = { code: string, message: string }` (e.g. `TEXT_BOX_CONTENT_NOT_EDITABLE`, `RECONSTRUCTION_APPROXIMATE`, `PAGE_COUNT_UNVERIFIED`).
- `ParsedResumeResponse` (public view; internal layout metadata from §5.1 is stripped):
  ```json
  { "id": "uuid (resume version id)", "project_id": "uuid", "source_document_id": "uuid",
    "source_format": "pdf|docx", "is_reconstructed": false, "version_number": 1,
    "created_by": "upload|edit_apply",
    "personal_info": { "full_name": null, "email": null, "phone": null, "location": null, "links": [] },
    "summary": null,
    "skills": [{ "category": null, "items": ["Python"] }],
    "education": [{ "institution": null, "degree": null, "field": null, "dates": null, "description": null }],
    "experience": [{ "job_title": null, "company": null, "dates": null, "location": null, "bullets": [] }],
    "internships": [ /* same shape as experience */ ],
    "projects": [{ "name": null, "description": null, "technologies": [], "links": [], "bullets": [] }],
    "certifications": [{ "name": "", "issuer": null, "year_or_dates": null }],
    "achievements": [{ "title": "", "description": null }],
    "publications": [{ "title": "", "venue": null, "year_or_dates": null }],
    "sections": [{ "section_id": "skills-1", "section_type": "skills", "heading": "Technical Skills", "text": "…" }],
    "warnings": [], "created_at": "…" }
  ```
  `sections[]` is the canonical ordered text-block list: `section_type ∈ personal_info|summary|skills|education|experience|internship|projects|certifications|achievements|publications|other`, and `section_id` is the stable target `EditPlan` edits refer to. `GET …/resume` returns the version `current_resume_version_id` points to, or `409 RESUME_REQUIRED` if none.
- `ParsedJDResponse`: `{ id (document id), project_id, title: string|null, raw_text, required_skills: [], preferred_skills: [], experience_requirements: string|null, responsibilities: [], qualifications: [], keywords: [], warnings: [], created_at }`.
- `POST …/analysis` request `{ "jd_document_id"?: uuid }` (defaults to the active JD) → `201 AnalysisReportResponse`. Errors: `409 RESUME_REQUIRED`, `409 JD_REQUIRED`, `404` if a supplied `jd_document_id` is not in this project.
- `AnalysisReportResponse`: `{ id, project_id, resume_version_id, jd_document_id, compatibility_score: number, score_breakdown: [{ "component": "required_skills|preferred_skills|keywords|experience_signal", "points": number, "max_points": number, "explanation": string }], matched_skills: [], missing_skills: [], relevant_projects: [string], suggestions: [{ "category": string, "message": string, "related_skills": [] }], is_official_ats_score: false, created_at }`. The score is the transparent heuristic of §5.3 — identical inputs always produce identical outputs, and `missing_skills` are discussion points only: neither analysis nor chat may add them to the resume as if held (AGENTS.md §5).

### 9.5 Chat, edit proposals, apply/reject

- `POST …/chat/messages` request `{ "content": string (1–8000 chars), "client_message_id"?: uuid }`. Requires a current resume (`409 RESUME_REQUIRED`); a JD is optional. `client_message_id` is an idempotency key: resending the same (project, client_message_id) returns the already-persisted turn instead of creating a duplicate/double Gemini call.
- **JSON mode** (default; also `?stream=false`) → `201 ChatTurnResponse`:
  ```json
  { "user_message": MessageResponse, "assistant_message": MessageResponse,
    "intent": "answer|edit_proposal|clarification|generate_request",
    "proposal": EditProposalResponse | null }
  ```
- **SSE mode** (`?stream=true` or `Accept: text/event-stream`) → `200 text/event-stream` with exactly these events: `token` → `{"delta": "…"}` (zero or more; concatenated deltas equal the persisted assistant text), then `done` → the full `ChatTurnResponse` JSON above, then close. Unrecoverable pre-stream failures (e.g. `503 GEMINI_NOT_CONFIGURED`) are returned as the normal error envelope **before** opening the stream, never as a mid-stream surprise. A chat turn **never applies edits and never generates files**: `generate_request` intent means the frontend next calls `POST …/generation` (#23). Applying is always the explicit separate call below (this sequencing is what makes proposals reviewable, per DEVELOPMENT_PLAN Phase 4→5).
- `MessageResponse`: `{ id, project_id, role: "user"|"assistant", content, intent: string|null, proposal_id: uuid|null, proposal_status: "proposed|applied|rejected|invalid"|null, base_resume_version_id: uuid|null, resulting_resume_version_id: uuid|null, created_at }`. Internal system prompts are never stored as, or returned in, history rows.
- `EditProposalResponse`: `{ proposal_id, base_resume_version_id, status, summary: string, edits: [{ "edit_id": string, "section_id": string|null, "section_type": string, "action": "replace|append|reorder_emphasis", "new_text": string, "rationale": string, "facts_used": [string] }], guardrail: { "passed": bool, "issues": [{ "code": string, "message": string, "edit_id": string|null }] }, created_at }`. A proposal whose guardrail fails is persisted with `status="invalid"` and cannot be applied (`409 PROPOSAL_NOT_APPLICABLE`) — the user sees the assistant's explanation, never a silently altered resume.
- `POST …/chat/edit-plans/{proposal_id}/apply` request `{ "edit_ids"?: [string] }` (omit = apply all guardrail-passing edits) → `201 { "new_resume_version": ParsedResumeResponse, "applied_edit_ids": [], "skipped_edit_ids": [], "warnings": [] }`. Errors: `404 PROPOSAL_NOT_FOUND`, `409 PROPOSAL_NOT_APPLICABLE` (already applied/rejected/invalid), `409 STALE_RESUME_VERSION` (the resume changed after the proposal was made — the user must re-confirm via a fresh chat turn; the backend never auto-rebases an edit onto different content). Success creates a new `ResumeVersion` (`created_by="edit_apply"`, linked to the proposal) and flips `current_resume_version_id`; previous versions stay readable (#14/#15).
- `POST …/chat/edit-plans/{proposal_id}/reject` `{}` → `200 { "proposal_id": "…", "status": "rejected" }`; rejecting an already-rejected proposal is idempotent `200`, rejecting an applied one is `409 PROPOSAL_NOT_APPLICABLE`.

### 9.6 Generation, preview, download

- `POST …/generation` request `{ "resume_version_id"?: uuid, "allow_unverified"?: bool = false }` (defaults to the current version; readability floors of §6.3 are server-side constants and are **not** client-tunable). → `201 GenerationResponse` even when the outcome is "needs user input" (processing succeeded; the outcome is data, not an HTTP error):
  ```json
  { "id": "uuid (generation attempt)", "project_id": "…", "resume_version_id": "…",
    "status": "succeeded|needs_input", "validation_status": "passed|unverified|failed",
    "required_user_action": "accept_unverified|shorten_content|null",
    "files": [{ "id": "…", "format": "pdf|docx", "media_type": "…", "size_bytes": 0,
                "page_count": 1, "validation_status": "passed|unverified",
                "download_url": "/api/v1/projects/{project_id}/generated-files/{file_id}/download?token=…",
                "preview_url": "/api/v1/projects/{project_id}/generated-files/{file_id}/preview?token=… (pdf only, else null)",
                "expires_at": "…" }],
    "overflow": { "message": "…", "longest_sections": [{ "section_type": "…", "heading": "…", "word_count": 0 }] } | null,
    "warnings": [], "created_at": "…" }
  ```
  Locked outcomes: **passed** (both exactly 1 page, validated) → `succeeded`, URLs present. **Overflow** after the §6.3 loop → `needs_input` + `required_user_action="shorten_content"` + `overflow.longest_sections` (the frontend surfaces this via chat so the user chooses what to shorten; a shorter version is then generated by re-calling this endpoint). **DOCX page-count unverifiable** (no LibreOffice, R2) with `allow_unverified=false` → `needs_input` + `required_user_action="accept_unverified"`, file metadata present but URLs `null`. With `allow_unverified=true` → `succeeded` with `validation_status="unverified"` and the `PAGE_COUNT_UNVERIFIED` warning retained in the response and UI — never presented as validated. Hard generation failures (converter crash, corrupt output) → `500 DOCUMENT_GENERATION_FAILED` envelope, and the failed attempt is still audit-logged (§10).
- PDF and DOCX in one response always come from the **same** resume version and the same finalized content (AGENTS.md §7); `preview_url` serves that identical validated PDF inline (`Content-Disposition: inline`), while `download_url` forces attachment (`filename="resume.pdf|docx"`). DOCX preview → `409 PREVIEW_PDF_ONLY`. Tokens are per-file, expire after `DOWNLOAD_TOKEN_TTL_MINUTES` (default 15), and are stored only as hashes (§10); missing/wrong token → `403 TOKEN_INVALID`, expired → `410 TOKEN_EXPIRED`. There is no refresh endpoint in v1 — re-running generation mints fresh files/URLs.
- `GET …/generated-files` and `…/{file_id}` return the same `GeneratedFile` shape (URLs `null` once expired/absent).

### 9.7 Error codes & status mapping (initial locked set)

| HTTP | `code` | When |
|---|---|---|
| 400 | `INVALID_FILE` | Empty upload, unreadable multipart |
| 403 / 410 | `TOKEN_INVALID` / `TOKEN_EXPIRED` | Download/preview token problems |
| 404 | `PROJECT_NOT_FOUND`, `DOCUMENT_NOT_FOUND`, `JD_NOT_FOUND`, `PROPOSAL_NOT_FOUND`, `GENERATED_FILE_NOT_FOUND`, `ANALYSIS_NOT_FOUND`, `RESUME_VERSION_NOT_FOUND` | Scoped lookups (an id from another project is a 404, never a leak); `JD_NOT_FOUND` applies to additive companion read #28 (no active JD), `PROPOSAL_NOT_FOUND` to #29 / apply / reject of a proposal not in this project |
| 409 | `RESUME_REQUIRED`, `JD_REQUIRED`, `STALE_RESUME_VERSION`, `PROPOSAL_NOT_APPLICABLE`, `PREVIEW_PDF_ONLY` | State prerequisites / conflicts (§9.4–9.6) |
| 413 | `FILE_TOO_LARGE` | Upload over `MAX_UPLOAD_MB` (details carry the limit) |
| 415 | `UNSUPPORTED_MEDIA_TYPE` | Extension/MIME/magic mismatch |
| 422 | `VALIDATION_ERROR`, `CORRUPT_DOCUMENT`, `EMPTY_RESUME`, `SCANNED_PDF_UNSUPPORTED` | Bad input; corrupt/empty/scanned-image-only documents |
| 429 | `GEMINI_QUOTA_EXCEEDED` | Upstream quota (mapped from Gemini, retryable) |
| 500 | `DOCUMENT_GENERATION_FAILED`, `INTERNAL_ERROR` | Generation crash / unexpected (message stays user-safe; detail logged server-side) |
| 502 | `GEMINI_UPSTREAM_ERROR` | Gemini/network failure after the one repair-retry |
| 503 | `GEMINI_NOT_CONFIGURED` | No key server-side (chat/edit paths only) |

New codes may be added additively; existing codes' meanings must not change within v1.

**Implemented-code confirmation (Task 12):** `TOKEN_INVALID` (403), `TOKEN_EXPIRED` (410), and `PREVIEW_PDF_ONLY` (409) are implemented exactly as tabled above (§9.6 token mechanics are confirmed in §14.9). `JD_NOT_FOUND` (404) and `PROPOSAL_NOT_FOUND` (404) are implemented for the additive companion reads #28–#29 (§14).

---

## 10. Database Architecture (SQLite v1 → PostgreSQL)

Implemented by the backend-developer in `backend/models/` (`database.py` engine/session, `orm_models.py` tables, `schemas.py` Pydantic DTOs — the schemas of §9 live here). SQLAlchemy is the only DB API the codebase uses; no raw SQL in routes/services.

### 10.1 Connection & portability rules

- `DATABASE_URL` env var (default: SQLite file `storage/ai_resume_architect.db`, path resolved from the project root in `config.py` so the DB location does not depend on the launch directory). Switching to PostgreSQL later = set `DATABASE_URL=postgresql+psycopg://…` + add the driver dependency at that time. **No code change.**
- Portable types only in v1: UUIDs as `CHAR(36)` strings, timestamps as timezone-aware UTC, JSON as SQLAlchemy `JSON` (maps to JSONB on PostgreSQL later without migration gymnastics). No SQLite-only or PG-only column types, defaults, or functions.
- SQLite connections enable `PRAGMA foreign_keys=ON`; WAL mode is enabled for the dev file DB. Schema creation in v1 is `create_all` for local development; **Alembic migrations are introduced before the first schema change to any non-throwaway database and before any PostgreSQL use** — that phase owns the first migration baseline.
- Every timestamp is set server-side. Deletes cascade in the ORM (`ondelete=CASCADE` on all `project_id` FKs); the service layer additionally removes the project's `storage/` directory (see §10.3).

### 10.2 Tables & fields (v1)

| Table | Fields (PK underlined by convention) | Notes |
|---|---|---|
| `projects` | `id` CHAR(36) PK · `title` VARCHAR(255) NOT NULL · `user_id` VARCHAR(64) NULL (always NULL in v1, reserved) · `active_resume_document_id` CHAR(36) FK→`documents.id` NULL · `active_jd_document_id` CHAR(36) FK→`documents.id` NULL · `current_resume_version_id` CHAR(36) FK→`resume_versions.id` NULL · `created_at`, `updated_at` | Session aggregate; the three pointers are the single source of "current" state — no boolean `is_current` flags to drift out of sync. |
| `documents` | `id` PK · `project_id` FK CASCADE NOT NULL · `kind` (`resume`/`jd`) · `source_type` (`upload`/`text`) · `original_filename` NULL · `stored_path` VARCHAR NULL (relative `uploads/<project_id>/<uuid>.<ext>`; NULL for text) · `media_type`, `extension` NULL · `size_bytes` INT NULL · `sha256` VARCHAR(64) NULL · `raw_text` TEXT NULL (JD text; resume plain-text cache) · `warnings_json` JSON NULL · `created_at` | Index `(project_id, kind, created_at)`. `stored_path` never contains user input beyond the server-generated UUID. |
| `resume_versions` | `id` PK · `project_id` FK CASCADE · `source_document_id` FK→`documents.id` · `base_version_id` FK→`resume_versions.id` NULL · `proposal_id` CHAR(36) NULL (chat proposal that produced this version) · `created_by` (`upload`/`edit_apply`) · `source_format` (`pdf`/`docx`) · `is_reconstructed` BOOL · `parsed_resume_json` JSON NOT NULL (**internal** object incl. §5.1 layout metadata) · `plain_text` TEXT · `edit_plan_json` JSON NULL · `version_number` INT · `created_at` | Internal JSON is stripped to the public view (§9.4) at the schema layer — routes never serialise this column directly. Index `(project_id, created_at)`. |
| `messages` | `id` PK · `seq` INTEGER (monotonic per project — stable ordering even within one timestamp tick) · `project_id` FK CASCADE · `role` (`user`/`assistant`) · `content` TEXT · `client_message_id` CHAR(36) NULL · `intent` VARCHAR NULL · `proposal_id` CHAR(36) NULL · `proposal_status` (`proposed`/`applied`/`rejected`/`invalid`) NULL · `base_resume_version_id` NULL · `resulting_resume_version_id` NULL · `edit_plan_json` JSON NULL · `guardrail_issues_json` JSON NULL · `created_at` | Unique `(project_id, client_message_id)` where not null (NULLs distinct) backs chat idempotency (§9.5). Index `(project_id, seq)`. |
| `analysis_reports` | `id` PK · `project_id` FK CASCADE · `resume_version_id` FK · `jd_document_id` FK · `compatibility_score` FLOAT · `report_json` JSON NOT NULL (full `AnalysisReportResponse` body from §9.4) · `created_at` | "Latest" = max `created_at` per project. `report_json` is the audit copy; the score column exists only for cheap sorting/filtering. Index `(project_id, created_at)`. |
| `generation_attempts` | `id` PK · `project_id` FK CASCADE · `resume_version_id` FK · `status` (`succeeded`/`needs_input`/`failed`) · `allow_unverified` BOOL · `result_json` JSON NULL (overflow detail, warnings, required_user_action) · `created_at` | One row per `POST …/generation` call, including failures — the paper trail for every §9.6 outcome. |
| `generated_files` | `id` PK · `project_id` FK CASCADE · `generation_id` FK→`generation_attempts.id` · `resume_version_id` FK · `format` (`pdf`/`docx`) · `stored_path` VARCHAR (`generated/<project_id>/<uuid>.<ext>`) · `size_bytes` INT · `sha256` VARCHAR(64) · `page_count` INT NULL (NULL ⇒ unverified) · `validation_status` (`passed`/`unverified`/`failed`) · `validation_details_json` JSON NULL · `download_token_hash` VARCHAR(64) · `token_expires_at` TIMESTAMPTZ · `created_at` | A generation attempt's PDF+DOCX pair share one `generation_id`. Raw tokens are never stored — only their SHA-256 hash; the raw token exists solely in the response URL. |

### 10.3 File↔DB consistency

Originals are write-once (never mutated, §6). Edited/generated artifacts are new files in new versions/attempts. Project delete: remove DB rows (cascade) **and** `storage/uploads/<project_id>/` + `storage/generated/<project_id>/`; a periodic orphan sweep (Phase 8) deletes directories with no `projects` row. The DB file itself lives at `storage/ai_resume_architect.db` and must be git-ignored (M6).

### 10.4 Locked env names (`backend/config.py`, extended in `.env.example` Phase 1)

`GEMINI_API_KEY` · `DATABASE_URL` · `MAX_UPLOAD_MB` (default 10) · `FRONTEND_ORIGIN` (default `http://localhost:5173`) · `DOWNLOAD_TOKEN_TTL_MINUTES` (default 15) · `LIBREOFFICE_PATH` (optional override; auto-detected `soffice` otherwise). A `GEMINI_MODEL` name, if used, is an ai-engineer Phase 4 decision inside `gemini_service` config — architecture deliberately does not lock a model name that may age out.

---

## 11. Module Boundaries, Ownership & Communication

Rule for all agents: a module owns its files below, exposes only the interfaces named here, and never reaches into another owner's internals. Cross-owner needs are **requests** (e.g. frontend needs a field → escalate to architect/backend; §9 changes need an ADR).

| Owner (agent file) | Owns | May call (interfaces only) | Must never |
|---|---|---|---|
| **frontend-developer** | `frontend/**` (incl. future `src/components|pages|assets`, `src/services/api.ts`, `src/types/`) | §9 endpoints only, via the typed client | Business logic beyond display formatting; any Gemini call; any API key in code/bundle; fake buttons (§9 has an endpoint for every control — if one is missing, request it) |
| **backend-developer** | `backend/main.py`, `backend/config.py`, `backend/routes/**`, `backend/models/**`, `backend/utils/**`, `requirements.txt`, `.env.example` | Agent/service interfaces defined in §4/§9–§10; owns the scaffolding those interfaces live behind | Gemini prompts/agent logic (ai-engineer); document-engine internals (document-engineer); frontend code |
| **ai-engineer** | `backend/agents/**`, `backend/services/gemini_service.py`, `backend/services/resume_analyzer.py`, JD interpretation logic in `backend/services/jd_parser.py` | `gemini_service` is the **only** Gemini client owner; analyzer/parser are called by routes directly | Write document files; invent facts (guardrail-checked, §9.5); add providers/frameworks without architect approval |
| **document-engineer** | `backend/document_engine/**`, `backend/services/resume_parser.py`, `backend/services/document_generator.py` | `utils/file_storage` paths; `ParsedResume`/`EditPlan` schemas from `models/schemas.py` | Gemini/agent logic; routes; mutating originals; claiming a page count it did not measure (R2) |
| **qa-engineer** | `tests/**` (incl. future `fixtures/`) | The §9 contract as test oracle | Edit application code to pass tests — defects go back to the owning agent |
| **architect** (this role) | `ARCHITECTURE.md`; architecture sections of the plan | — | Implement features; edit `backend/`, `frontend/`, `tests/`, `storage/` |
| **project-manager** | `DEVELOPMENT_PLAN.md`, README status | — | Write code; mark unverified work complete |

Shared-file tie-breakers (the two genuine overlaps): in `jd_parser.py`, the document-engineer owns *text extraction mechanics* (reusing `resume_parser`/engine utilities) and the ai-engineer owns *JD interpretation* (skills/requirements extraction into `ParsedJD`). In `models/schemas.py`, the backend-developer owns the file and §9 DTOs; ai/document engineers propose schema additions through it — nobody forks a parallel schema. Dependency direction is always `routes → agents/services → document_engine/models/utils`; `document_engine` and parsers never import `agents/`, and `gemini_service` never imports document code.

**Agent communication (locked, expands §4's flow):** the chat route (§9.5) is the only entry into `conversation_agent`. Per turn the agent assembles context from the DB (§6.4), calls Gemini **only** via `gemini_service`, and returns `{reply_text, intent, EditPlan?}` after Pydantic validation + factual guardrails. The agent **does not write files**: applying a proposal is the separate apply endpoint (#21), which calls `document_generator`/`document_engine` to write a new version; generating downloads is #23. Semantic shortening for the one-page loop likewise happens only as a visible, user-approved chat `EditPlan` followed by regeneration — `document_generator` performs only deterministic spacing/margin optimisation itself (ADR-004). Parsers and the analyzer are pure services called directly by routes and are fully testable with no API key.

---

## 12. Technical Decision Records (ADR)

Status key: **Accepted** = locked for implementation; downstream phases build on it. **Accepted w/ limitation** = locked, with the stated honest-degradation path. **Pending user gate** = fallback is locked now, but the preferred option needs a user decision at the noted phase.

| ADR | Decision | Rationale | Trade-offs / consequences | Status |
|---|---|---|---|---|
| **ADR-001 Agent vs service** | One LLM-driven `agents/conversation_agent` + deterministic services for parsing, matching, document writing, validation (§4, §11). No multi-agent framework. | Parsers/scoring/page-counting are deterministic pipelines; wrapping them as autonomous LLM agents adds cost, latency, nondeterminism and debuggability debt with no quality gain. A single orchestrator keeps the conversational surface (AGENTS.md §4) intact. | The agent's `EditPlan` becomes the critical contract (§9.5) and needs the guardrail + approval machinery around it. If a future phase proves a sub-agent genuinely helps (e.g. long-doc JD analysis), it enters as a new ADR, not by stealth. | **Accepted** |
| **ADR-002 DOCX preservation** | Edit a copy of the original DOCX in place, run-preserving (§6.1). Text boxes/SmartArt: detected at parse, warned, not editable via python-docx. | The only approach that truly inherits fonts/styles/tables/headers/margins instead of approximating them (AGENTS.md §3A). | Text-box and some field-code content is unreachable in v1; XML-level fallback is a Phase 5 stretch decision, not promised. UI must say so plainly (`TEXT_BOX_CONTENT_NOT_EDITABLE` warning). | **Accepted w/ limitation** |
| **ADR-003 PDF reconstruction** | Extract span geometry (PyMuPDF + pdfplumber cross-check), rebuild a faithful DOCX, render the deliverable PDF from it; in-place PDF redaction only for short, length-compatible edits (§6.2). Scanned/image-only PDFs rejected (no OCR in v1). | There is no reliable way to reflow arbitrary PDF text in place; geometry reconstruction preserves order, fonts, sizes and structure as closely as tooling allows, and makes DOCX+PDF outputs consistent by construction. | Pixel-identical reconstruction of designed PDFs (icons, photos, complex graphics) is not achievable — `is_reconstructed` + warning make approximation explicit, never silent. Two-column/table fixtures gate the quality bar (Phase 2/5 tests). | **Accepted w/ limitation** |
| **ADR-004 One-page loop** | Render → measure → optimise: spacing (floor-bound) → margins (≥~0.4in) → **stop and ask the user** via chat-proposed shortenings (§6.3, §9.5–9.6). Body font floor 9.5pt is a hard server-side constant. | AGENTS.md §3B forbids unreadable shrinkage and silent deletion; a measured loop with floors is the only honest way to guarantee "exactly one page" for both formats. Routing semantic shortening through visible `EditPlan`s keeps users in control of their own content. | Some resumes legitimately need a user decision round-trip — by design (§9.6 `needs_input`). Word-vs-LibreOffice pagination drift is mitigated by aiming ≤~97% page fill (R6). | **Accepted** |
| **ADR-005 LibreOffice vs ReportLab** | Preferred PDF render + DOCX page-count: LibreOffice headless **if available**. Fallback (current machine, R2): ReportLab reconstruction for PDF; DOCX page count reported `unverified`, downloads gated on explicit user acceptance (§9.6). | LibreOffice renders the *user's actual DOCX*, giving true DOCX≡PDF content equivalence and a real page count. ReportLab guarantees a PDF without system installs but cannot measure the DOCX. | Until the user approves installing LibreOffice (Phase 6 gate), DOCX outputs carry an unverified label — the system must never fake a count. Installing LO later changes nothing in §9's contract. | **Fallback Accepted; LO install = Pending user gate (Phase 6)** |
| **ADR-006 Gemini memory** | Stateless Gemini calls; context rebuilt per turn from DB (resume/JD/analysis JSON + last N messages), structured-JSON output, Pydantic-validated, one repair-retry; SSE streaming for chat (§6.4, §9.5). | Survives restarts, is unit-testable with a fake client (no key needed — critical while no key is configured), and keeps the door open to swapping models behind `gemini_service`. | Payload size grows with N — bounded by taking last-N messages and summaries-as-JSON rather than raw history; long sessions rely on the persisted `ParsedResume`, which is the actual memory that matters. | **Accepted** |
| **ADR-007 Storage, DB & Android readiness** | Per-project UUID-named files under `storage/` (§6.5/§10.3); SQLite v1 behind SQLAlchemy with `DATABASE_URL` → PostgreSQL later (§10.1); versioned, stateless, cookie-free REST/SSE contract keyed by `project_id`, `user_id` column reserved (§6.7, §9–§10). | Uploaded PII needs boring, auditable handling; SQLite keeps v1 zero-admin while the portable-type rules make the PG move a config change; an API-first contract lets a future Android client reuse everything without scraping or session cookies. | No auth in v1 means the app is single-user/local-trust only — acceptable for the local-first v1 goal, explicitly out of scope before any multi-user deployment. Download tokens exist precisely because there is no session to authorise on. | **Accepted** |
| **ADR-008 Frontend⇄backend** | FastAPI `/api/v1` REST+OpenAPI, multipart uploads, SSE only for chat; frontend is a thin typed client mirroring §9 schemas; preview serves the validated PDF artifact itself (§6.6). | One contract, free OpenAPI docs, browser-native streaming without WebSocket operational cost; preview being the download artifact removes a whole class of "looks different" bugs. | Generation is synchronous HTTP in v1 (fine locally); preview of DOCX is not offered (PDF-only, §9.6) rather than faked in-browser. | **Accepted** |
| **ADR-009 Dependency pins as implemented (Task 12)** | Primary Gemini SDK is the successor **`google-genai==2.33.0`** (all calls still solely via `gemini_service`, §6.4/ADR-006 — no contract or boundary change); **`cryptography==41.0.7`** pinned; **`pydantic` upgraded 2.9.2 → 2.14.4**, verified working with **FastAPI 0.115.6**; SQLAlchemy installed on this 32-bit host with the **`greenlet` dependency skipped (`--no-deps` workaround), sync-only** use. | The legacy `google-generativeai` SDK is end-of-life and intermittently returned 504s in live testing; the successor SDK was live-verified (a 126 s chat turn completed end-to-end). `cryptography==41.0.7` is the line that ships a usable 32-bit `win32` wheel for this Python 3.10.11 32-bit host (R1, §13.2); newer releases assume 64-bit. pydantic 2.14.4 was verified against the pinned FastAPI 0.115.6 rather than assumed compatible. greenlet has no usable 32-bit wheel here and is only needed by SQLAlchemy's async support, which this codebase does not use. | Revisit the `cryptography` pin (and drop the greenlet workaround) if/when the host moves to 64-bit Python — on 64-bit, current wheels remove both constraints. Until then: **sync-only** SQLAlchemy (no async engine/session) is a hard constraint of the as-built environment, and any future async DB work reopens ADR-009. The Gemini SDK swap is contained by the `gemini_service` port (ADR-006), so it required no §9 change. | **Accepted (as implemented, Stages 01–11)** |

## 13. Technical Dependencies, Environment Gates & Plan Recommendations

### 13.1 Dependencies (introduced per phase by their owners; nothing installed by this task)

| Dependency | For | Introduced | Owner | Gate |
|---|---|---|---|---|
| `fastapi`, `uvicorn`, `pydantic` (+ `pydantic-settings` if config needs it), `python-multipart`, `sqlalchemy` (2.x) | API, config, uploads, DB (§9–§10) | Phase 1 | backend-developer | R1 wheel check (below) |
| `python-docx`, `PyMuPDF`, `pdfplumber` | Parsing/editing/reconstruction (§6.1–6.2) | Phase 2 | document-engineer | R1 wheel check |
| `google-generativeai` **or its current successor SDK** (ai-engineer verifies the live SDK name at Phase 4; isolating all calls in `gemini_service` makes this a one-file decision) | Gemini (§6.4) | Phase 4 | ai-engineer | Key needed only for live tests |
| `reportlab` | Fallback PDF path (ADR-005) | Phase 6 | document-engineer | — |
| LibreOffice headless (system install) | Preferred render/page-count (ADR-005) | Phase 6 | user decision | **Pending user gate** |
| `react`, `react-dom`, `typescript`, `vite`, `tailwindcss` (+ PostCSS) | Frontend shell | Phase 1 | frontend-developer | Node v22.23.0 verified OK |
| `react-pdf` (only if native viewer proves insufficient) | Preview pane | Phase 7 decision | frontend-developer | Not locked |

`requirements.txt` currently lists the planned Python set unpinned and none are installed; Phase 1 pins versions in a fresh venv (globally preinstalled `pytest`/`SQLAlchemy 1.4` are not to be relied on).

### 13.2 Environment implications (verified facts → what they block, and what they do not)

- **Python 3.10.11 32-bit (R1):** Phase 1 must prove the pinned wheels (esp. PyMuPDF) import in a venv. **Non-blocking for Task 02's contract work.** If a wheel is unavailable on 32-bit, the fallback is user-approved installation of 64-bit Python 3.11/3.12 — an escalation, not something any agent does unilaterally. §9 is unaffected either way.
- **LibreOffice absent (R2):** covered by ADR-005 fallback + §9.6 unverified gating. **Non-blocking until Phase 6**, where "install LibreOffice vs accept labelled unverified DOCX counts" is a user decision.
- **No Gemini API key:** Phases 1–3 are fully deterministic and unaffected; Phase 4 proceeds with mocked-client tests and `gemini_configured: false` health/chat behaviour. **Non-blocking for Task 02**; a key in `.env` is needed only for live Phase 4 verification.
- **Node v22.23.0:** suitable for current Vite/React tooling. No gate.
- **Not a git repository:** `.gitignore` already anticipates a repo (and needs the M6 DB addition); initialising git is a user/PM housekeeping decision, not an architecture blocker.

### 13.3 Recommended `DEVELOPMENT_PLAN.md` changes (for the project-manager — not edited here)

1. **Phase 1:** amend the health expected-output to the locked superset `{status, version, gemini_configured, libreoffice_available}` (§9.3); add the M2 cleanup (delete empty `backend/agents/resume_agent.py` + `job_matching_agent.py`) and the M6 `.gitignore` addition (`storage/*.db`) to the file list.
2. **Phase 4:** state explicitly that a `generate_request` chat intent does **not** generate documents in the agent — the frontend calls `POST /generation` (§9.5). Add §9.5's idempotency (`client_message_id`) and pre-stream `503` behaviour to the task list.
3. **Phase 6:** reword optimisation step (c): semantic shortening is a user-approved chat `EditPlan` + regenerate cycle, not a silent Gemini rewrite inside `document_generator` (ADR-004); replace "unverified is visibly labelled" with the locked §9.6 gating (`needs_input` unless `allow_unverified=true`).
4. **Phases 1–6 acceptance:** reference ARCHITECTURE §9 as the contract oracle (envelope, error codes in §9.7, SSE event shapes) so QA tests assert the locked wire format, not ad-hoc payloads.
5. **Phase 1 gate wording:** keep the R1 64-bit Python escalation, but note it does not block Task 02 skeleton work (§13.2).

---
*Milestone 1 / Task 01 complete: architecture approved as documented above — §9 API contracts are locked for Task 02. Remaining user gates (§13.2) are downstream (R1 wheels→Phase 1 check, Gemini key→Phase 4 live tests, LibreOffice→Phase 6) and block none of Task 02. No code has been written by the architect.*

---

## 14. Implementation amendments (deviations from §9 as locked)

Added at Task 12 (final deviation update, 2026-12-14). Each item below is an **additive amendment or an explicit deviation** from §9/§10 as locked at Milestone 1; §1–§13 above are preserved unchanged except for the §9.2/#28–#29 and §9.7 additions. Where an item says "confirms", the implementation matches the locked text and is recorded here only so the as-built behaviour is unambiguous.

### 14.1 Versions list returns summaries, not full `ParsedResume` objects
`GET /projects/{project_id}/resume/versions` (#14) returns lightweight **summary rows** (version metadata: ids, `version_number`, `created_by`, `source_document_id`/`source_format`, timestamps, and similar list-level fields), **not** a full `ParsedResumeResponse` per version. The full public view of a single version remains exactly as locked: `GET …/resume` (#13, current version) and `GET …/resume/versions/{version_id}` (#15, one version). Rationale: a history list must stay cheap as versions accumulate; nothing is lost, since any version's full content is one #15 call away.

### 14.2 Zero-applied apply returns `200` with `new_resume_version: null` (additive `edit_results`)
`POST …/chat/edit-plans/{proposal_id}/apply` (#21) returns **`201`** with a new `ParsedResumeResponse` only when at least one edit is actually applied and a new `ResumeVersion` is created (§9.5). If **zero edits end up applied** (e.g. the caller's `edit_ids` selection, after guardrail/staleness filtering, matches nothing applicable), the call instead returns **`200`** with `{ "new_resume_version": null, "applied_edit_ids": [], "skipped_edit_ids": […], "edit_results": […] }`. `edit_results` is an **additive** field (allowed by §9's preamble): one per-edit outcome record (edit id + applied/skipped disposition and reason), so the UI can explain precisely what did not happen. No new version is created and `current_resume_version_id` does not move in the zero-applied case; error codes for genuinely inapplicable proposals (`404 PROPOSAL_NOT_FOUND`, `409 PROPOSAL_NOT_APPLICABLE`, `409 STALE_RESUME_VERSION`) are unchanged.

### 14.3 Proposal-detail shape (#29)
The additive companion read `GET …/chat/edit-plans/{proposal_id}` (#29) returns the `EditProposalResponse` of §9.5 **plus** two additive fields already present on the persisted message/proposal record: **`resulting_resume_version_id`** (`null` until/unless an apply creates a version — then the created version's id) and **`intent`** (the chat turn's intent that produced the proposal, e.g. `edit_proposal`). Each edit in `edits[]` carries the **dual `section` / `section_id` keys**: `section_id` is the stable canonical target (§9.4 `sections[]`), and `section` is retained alongside it for consumers written against the looser vocabulary — both keys are present on every edit, and `section_id` is authoritative for apply. A proposal id from another project is `404 PROPOSAL_NOT_FOUND` (§9.7), consistent with §9.1's no-leak rule.

### 14.4 Proposal persistence: guardrail-passing subset is stored as `proposed`; invalidation only when *every* edit fails
This amends the §9.5 sentence "A proposal whose guardrail fails is persisted with `status="invalid"`". As implemented, a chat turn persists the **guardrail-passing subset of edits as the proposal** (`status="proposed"`, i.e. applicable), with the failing edits' issues recorded in `guardrail.issues[]` (§9.5 shape) so the user still sees *why* part of the model's draft was withheld. The proposal is persisted as **`invalid`** — and therefore cannot be applied (`409 PROPOSAL_NOT_APPLICABLE`) — **only if every edit in it guardrail-fails** (i.e. the passing subset is empty). Partial guardrail failure thus degrades to "apply what's safe, show what was dropped", never to silently applying a failing edit.

### 14.5 SSE single-token-then-done invariant
Confirms and tightens §9.5 for the as-built streamer: in `?stream=true` mode the response emits **exactly one `token` event** (`{"delta": "…"}` carrying the full persisted assistant reply text) **followed by exactly one `done` event** (the full `ChatTurnResponse` JSON), then closes. The §9.5 invariant "concatenated deltas equal the persisted assistant text" therefore holds trivially. Pre-stream failures still return the normal error envelope before the stream opens (e.g. `503 GEMINI_NOT_CONFIGURED`); a chat turn still never applies edits and never generates files (apply = #21, generation = #23).

### 14.6 Action wire mapping: `reorder_emphasis` (wire) ⇔ `emphasize` (agent), translated at the route layer
The §9.5 wire vocabulary for `EditProposalResponse.edits[].action` is `replace|append|reorder_emphasis`. The conversation agent's internal/proposed action name for the third case is **`emphasize`**. The mapping `emphasize` (agent) → `reorder_emphasis` (wire) is performed **at the route layer** when serialising a proposal (and is the only place the two vocabularies meet); the agent is unchanged internally and the wire contract is unchanged from §9.5. Consumers only ever see `reorder_emphasis`.

### 14.7 Additive DB columns: `documents.parsed_jd_json`, `resume_versions.working_path`
Two columns were added beyond the §10.2 v1 tables, both additive (existing columns and portable-type rules of §10.1 unchanged):
- **`documents.parsed_jd_json`** — the persisted `ParsedJD` JSON for a JD document, so the active JD can be re-served by companion read #28 (`GET …/jd`, §14.3's sibling) and reused by analysis without re-parsing the source file.
- **`resume_versions.working_path`** — path (relative, per §6.5 rules) to that version's **working DOCX** (§14.8), i.e. the editable copy from which generation renders. The immutable original upload (`documents.stored_path`) is never mutated (§6.1/§10.3).

### 14.8 Version working files live at `storage/generated/<project>/versions/<id>.docx`
Each resume version's working DOCX is stored at **`storage/generated/<project_id>/versions/<version_id>.docx`** (server-generated UUIDs only, per §6.5). Applying an edit (§14.2) copies/derives the new version's working file from its base version's and edits that copy (run-preserving, §6.1); uploads under `storage/uploads/<project_id>/` remain write-once originals, and final generation artifacts keep the §9.6/§10.2 `generated-files` locations. Project delete (§10.3) removes the `versions/` tree with the rest of `storage/generated/<project_id>/`.

### 14.9 Generation/download token mechanics (as implemented — confirms §9.6/§10)
Confirmed as built: download/preview tokens are **per-file**, the raw token exists **only in the response URL**, and the database stores **only its SHA-256 hash** (`generated_files.download_token_hash`, §10.2). Default TTL is **`DOWNLOAD_TOKEN_TTL_MINUTES` = 15 minutes** (§10.4). Missing/wrong token → **`403 TOKEN_INVALID`**; expired token → **`410 TOKEN_EXPIRED`**; DOCX (non-PDF) preview → **`409 PREVIEW_PDF_ONLY`** (§9.7, "implemented-code confirmation"). There is still no token-refresh endpoint in v1 — re-running generation (#23) mints fresh files/URLs, as locked.

---

## 15. Implementation status, known limitations & release review (Task 12)

### 15.1 Status of Stages/Tasks 01–11 (QA evidence as reported for Task 12)
Implementation Stages **01–11 are complete** and QA-verified, as reported to this Task 12 review: **pytest 18/18 passing** and **Playwright E2E 12/12 passing, including a live-Gemini chat turn**. The end-to-end journey (upload → parse → JD → analyse → conversational edit proposal → apply → generate → download) is wired against the §9 contract (as amended by §14) with no placeholder controls. This section records the architect's release review of that evidence; formal phase/task completion marking remains the project manager's record, verified by QA (§11), and is not asserted by this document.

### 15.2 Known limitations (honest, as-built)
- **LibreOffice is absent on this host ⇒ DOCX page count is unverified everywhere.** Per ADR-005/R2, the fallback ReportLab-generated PDF is produced and **labelled** (`validation_status="unverified"`, `PAGE_COUNT_UNVERIFIED` warning, URLs only behind the §9.6 `allow_unverified` gate), and the DOCX's true pagination is **never claimed**. PDF page counts *are* mechanically verified (PyMuPDF); DOCX one-page-ness is **unverified without LibreOffice** on every generated artifact in this build. **Recommendation:** the host owner should install LibreOffice (headless `soffice` on PATH, or set `LIBREOFFICE_PATH`, §10.4) so the verified DOCX gate can run — an install decision for the host/user, deliberately **never performed by an agent** in this project. Until then the §9.6 unverified labelling is the correct, honest behaviour and must not be "fixed" by asserting a count.
- **Live Gemini latency is high and variable:** observed **54 s – 1.9 min per chat turn** (including one live-verified 126 s turn, ADR-009), and a transient upstream error was observed and handled gracefully (mapped to the §9.7 Gemini error codes, no crash, conversation state intact). Users must expect slow turns on this key/tier; deterministic paths (parsing, matching, generation) are unaffected and keyless. No latency SLA is claimed by this architecture.
- **Parser/reconstruction heuristics on complex layouts are approximate.** Two-column and heavily designed PDFs are reconstructed from span geometry (§6.2/ADR-003): section order and text are preserved in tests, but **pixel fidelity is untested and not guaranteed** (icons, photos, text boxes, SmartArt and scanned/image-only PDFs remain the documented limits — §6.1–6.2, ADR-002/003, R3/R4). The UI's `is_reconstructed`/warning labelling (§9.4) is the contract; exact preservation is claimed only for in-place DOCX editing (§6.1).
- **Python 3.10.11 32-bit host constraints persist (R1).** The as-built environment works around them via ADR-009 (`cryptography==41.0.7` for a 32-bit `win32` wheel — revisit on any move to 64-bit; SQLAlchemy sync-only with the `greenlet --no-deps` workaround). A future move to 64-bit Python 3.11/3.12 would retire both workarounds but is out of scope for this release.
- **v1 scope limits unchanged (§8):** no accounts/auth (single-user/local-trust; `user_id` reserved NULL), no OCR, no cloud storage, no cover letters, no native Android app — the API is kept ready for Android (§15.3) but no client ships in this release.

### 15.3 Android readiness
The as-built contract is **stable and Android-ready**: versioned `/api/v1`, **29 operations** (§9.2 as amended), stateless per request with all session state server-side keyed by `project_id` (§6.7/§11, ADR-007), snake_case JSON with one error envelope (§9.1/§9.7), multipart uploads, SSE for chat only (§14.5), and hash-only expiring download tokens (§14.9). A future native Android client can consume exactly this contract unchanged; the only anticipated §9 change before any multi-user/Android deployment is auth (§8/ADR-007), which would be an additive, versioned change — not a break to the operations above.

### 15.4 Final architecture verdict
**The system is release-ready conditionally — the sole condition being the DOCX one-page verification gate.** Stages 01–11 are complete with QA evidence (pytest 18/18; Playwright E2E 12/12 including live Gemini chat); the §9 contract stands as locked with only the additive §14 amendments and ADR-009 recorded; and limitations are honestly labelled rather than hidden (§15.2). **It may ship as conditionally release-ready now, with DOCX outputs explicitly carrying their unverified label; the condition is discharged only when LibreOffice is installed on the host (by the host owner, never by an agent) and a generated DOCX is verified at exactly one page through the §9.6 gate.** Until that gate passes, any claim that "the DOCX is verified one-page" would be false, and this architecture does not make it.
