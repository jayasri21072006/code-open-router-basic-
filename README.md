# AI Resume Architect

Gemini-powered Conversational AI Resume Builder and Job Application Assistant. Upload an existing PDF or DOCX resume (its template is preserved — DOCX files are edited in place on a copy, PDFs are reconstructed from extracted layout geometry) plus a job description (paste or file), analyse the match, then chat with the Gemini agent to tailor sections with grounded, guardrail-checked edits — nothing is invented. Review and apply proposed edits, then generate and download a one-page PDF + DOCX pair from the same finalized resume version.

> **Status: PROJECT COMPLETE — conditionally release-ready (2026-12-14).**
> ⚠ **DOCX one-page is UNVERIFIED until the host installs LibreOffice** — outputs are labelled unverified
> (see Known limitations). Never treat a DOCX from this host as verified one-page.
> Full specification: `AGENTS.md`. Architecture/contract: `ARCHITECTURE.md`. Progress record: `DEVELOPMENT_PLAN.md`.

## Quick start (Windows, this workspace on D:)

Prerequisites: Python 3.10 (this host: 3.10.11 **32-bit** — see the SQLAlchemy note below), Node.js + npm
(frontend scripts in `frontend/package.json`: `dev`, `build`, `preview`, `typecheck`).
Work on **D:** (`D:\agentic project`) — the C: drive is critically low on this machine.

### 1. Backend venv + dependencies

```powershell
cd D:\agentic project
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
```

On **64-bit Python** a plain install resolves everything (including `greenlet`) normally:

```powershell
pip install -r requirements.txt
```

**⚠ This host (Python 3.10.11 32-bit) — plain `pip install -r requirements.txt` FAILS at `greenlet`**:
SQLAlchemy 2.0.36 declares `greenlet` for AMD64 OS, but greenlet publishes no 32-bit `win32` wheel and
there is no MSVC toolchain to build it. As documented in `requirements.txt` (R1 note), install the pinned
set, then SQLAlchemy with `--no-deps` (greenlet is only used by SQLAlchemy's asyncio extension, which this
codebase never uses — synchronous sessions only; sync ORM import/use is verified):

```powershell
pip install fastapi==0.115.6 uvicorn==0.32.1 pydantic==2.14.4 python-multipart==0.0.18 pytest==8.3.4 httpx==0.29.0 python-docx==1.2.0 PyMuPDF==1.28.2 pdfplumber==0.11.10 google-genai==2.33.0 cryptography==41.0.7 python-dotenv==1.2.4 reportlab==5.1.0
pip install --no-deps sqlalchemy==2.0.36
```

Generic equivalent (any OS/shell): `python -m venv .venv`, activate the venv for your platform, apply the
same two install commands above on 32-bit Windows, or `pip install -r requirements.txt` on 64-bit Python.

### 2. Environment

Copy the example and set your key (real environment variables take precedence over `.env`; never commit `.env`,
never put the key in frontend code):

```powershell
copy .env.example .env
# edit .env: set GEMINI_API_KEY=... (leave empty for keyless deterministic paths: parsing/matching/generation work, chat reports not-configured)
```

### 3. Run backend + frontend (two terminals)

Backend, from the project root:

```powershell
cd D:\agentic project
.venv\Scripts\Activate.ps1
uvicorn backend.main:app --port 8000
```

Frontend (Vite dev server on port 5173, per `frontend/vite.config.ts`):

```powershell
cd D:\agentic project\frontend
npm install
npm run dev
```

Open <http://localhost:5173>. Health check: `GET http://127.0.0.1:8000/api/v1/health` returns status plus
`gemini_configured` / `libreoffice_available` booleans only (never the key).

## Configuration

Server-side settings (`backend/config.py`; `.env` loaded at startup without overriding real env vars).
`.env.example` ships the first four; the rest are optional overrides read by `config.py` / `gemini_service.py`:

| Variable | Default / example | Purpose |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./storage/app.db` (example); if unset, `<project-root>/storage/app.db` | SQLAlchemy DB URL (SQLite v1; PostgreSQL via this var later, ARCHITECTURE §10) |
| `FRONTEND_ORIGIN` | `http://localhost:5173` | CORS-allowed dev frontend origin |
| `MAX_UPLOAD_MB` | `10` | Upload size limit (MB) |
| `GEMINI_API_KEY` | _(empty in example)_ | Gemini API key, server-side only; empty = not configured |
| `GEMINI_MODEL` | optional; default `gemini-flash-latest` (`backend/services/gemini_service.py`) | Gemini model name override |
| `GEMINI_TIMEOUT_SECONDS` | optional; default `180` (`gemini_service.py`) | Per-call Gemini timeout |
| `DOWNLOAD_TOKEN_TTL_MINUTES` | `15` (`config.py`) | Download/preview token lifetime |
| `LIBREOFFICE_PATH` | optional (`config.py`) | Path to LibreOffice `soffice`; otherwise auto-detected on PATH |

## Tests

### Python (pytest)

From the project root, using the venv:

```powershell
.venv\Scripts\python -m pytest
```

(`.venv\Scripts\pytest` is the equivalent venv entry point.) Suites live in `tests/`:
`test_resume_parser.py`, `test_api_journey.py`, `test_gemini_service.py`, `test_document_generation.py`,
`test_one_page_validation.py`, `test_security_uploads.py`, plus `fixtures/`.
At QA closure: **18 passed in 12.31s** (recorded in `DEVELOPMENT_PLAN.md` tracker / ARCHITECTURE §15.1).

### Playwright E2E (browser)

Two-server prerequisite (honest note): `tests/playwright.config.ts` starts **no** web servers — both servers
must already be running (backend on :8000 and frontend dev on :5173, as in Quick start; the QA final run
started them manually). The config uses system Chrome via `channel: 'chrome'` (no browser download),
desktop + mobile (Pixel 5) projects. `@playwright/test` is intentionally not in `package.json`; install it
into `frontend/` without saving, then run from `frontend/`:

```powershell
cd D:\agentic project\frontend
npm i --no-save @playwright/test
$env:NODE_PATH = "D:\agentic project\frontend\node_modules"
npx playwright test --config ../tests/playwright.config.ts
```

At QA closure the final run recorded **12 passed / 12 skipped-by-design (cross-project) in 2.8m**, with the
downloaded PDF verified at exactly 1 page and DOCX content equivalence checked — see tracker Task 11.
Artefacts/reports are directed to D: (`tests/.pw-artifacts/`) by the config because C: is nearly full.

## Known limitations

- **DOCX one-page UNVERIFIED on this host:** LibreOffice is not installed, so DOCX→PDF rendering/page-count
  is unavailable. The fallback PDF (ReportLab) is produced and labelled `unverified` / `PAGE_COUNT_UNVERIFIED`
  behind the explicit `allow_unverified` gate — **never claim a DOCX is verified one-page from this host**.
  Install LibreOffice yourself (host decision), put `soffice` on PATH or set `LIBREOFFICE_PATH`, and re-verify,
  to discharge the condition. PDF page counts *are* mechanically verified (PyMuPDF).
- **Python 3.10 32-bit host:** plain `pip install -r requirements.txt` fails at `greenlet` — use the documented
  SQLAlchemy `--no-deps` workaround above (sync-only). Moving to 64-bit Python resolves this (and the
  `cryptography==41.0.7` pin, see `requirements.txt` / ARCHITECTURE ADR-009).
- **Gemini latency/quota:** live chat turns took **54s–1.9min/turn** in testing on this key/tier; quota or
  upstream errors are mapped to user-safe errors without crashing. Deterministic paths (upload/parse, JD,
  matching, generation) work keyless. No latency SLA.
- **PDF reconstruction is approximate:** designed/two-column PDFs are rebuilt from span geometry — section
  order/text preserved in tests, but pixel fidelity (icons, photos, graphics) is not guaranteed; the UI labels
  reconstructions. Exact preservation is claimed only for in-place DOCX editing.
- **Scanned/image-only PDFs unsupported** (no OCR in v1) — rejected with a clear error.
- **Text boxes / SmartArt / some field codes in DOCX are view-only** (not reachable via python-docx) —
  detected at parse time and surfaced as a warning instead of silently failing.
- **v1 scope:** single-user/local only (no accounts/auth), local storage, no cover letters, no native Android
  app (the versioned API is Android-ready — ARCHITECTURE §15.3).

## Project structure & docs

- `AGENTS.md` — full product specification and development rules.
- `ARCHITECTURE.md` — §3 project structure, §9 API contract (as amended by §14 implementation amendments;
  §15 status/limitations/release verdict), §12 ADRs (incl. ADR-009 dependency pins as implemented).
- `DEVELOPMENT_PLAN.md` — phase plan + single-source progress tracker (Tasks 01–12 COMPLETE, conditionally
  release-ready; release caveats at the top of the tracker section).
- `backend/` — FastAPI app (`main.py`, `config.py`), `routes/`, `agents/` (single conversational agent),
  `services/` (Gemini sole client owner, parsers, analyzer, generator), `document_engine/`
  (DOCX/PDF editing + validation), `models/`, `utils/`.
- `frontend/` — React + TypeScript + Vite + Tailwind (`src/pages`, `components`, `services/api.ts`, `types/`).
- `tests/` — pytest suites + fixtures, Playwright config (`tests/playwright.config.ts`) and `e2e/`.
- `storage/` — uploads/generated (git-ignored runtime data; SQLite DB under `storage/` per config).
- `.opencode/agents/` — specialist agent definitions (architect, backend-developer, frontend-developer,
  ai-engineer, document-engineer, qa-engineer, project-manager) and `.opencode/skills/` (incl.
  `playwright-testing`, `project-management`) used to build and verify this project.
