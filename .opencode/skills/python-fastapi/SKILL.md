---
name: python-fastapi
description: Use when building or reviewing the Python FastAPI backend — REST endpoints, Pydantic schemas, async patterns, file uploads, settings, and error handling.
---

# Python + FastAPI — AI Resume Architect Backend

## When to use
Any work in `backend/`: `main.py`, `config.py`, `routes/`, services, upload endpoints.

## Recommended stack
FastAPI + Uvicorn, Pydantic v2 models, SQLAlchemy 2.x sessions, `python-multipart` for uploads, `pydantic-settings` (or env-reading in `config.py`) for settings. Test with FastAPI `TestClient` + pytest.

## App and routing patterns
- `main.py` = app factory only: create app, mount versioned routers under `/api/v1`, register exception handlers, CORS for the configured frontend origin. No business logic here.
- One router file per resource (`routes/projects.py`, `documents.py`, `analysis.py`, `chat.py`, `generation.py`), each with its own prefix/tags. Handlers stay thin: validate → call service/agent → return schema.
- Return Pydantic response models (`response_model=...`) on every endpoint so OpenAPI stays the contract the frontend/Android code against.
- Health endpoint: `GET /api/v1/health` returns status plus dependency probes that matter (DB reachable, LibreOffice present/absent — reported, never faked).

## Pydantic validation
- Define every request/response and every inter-service payload in `backend/models/schemas.py` (`ParsedResume`, `ParsedJD`, `AnalysisReport`, `EditPlan`, DTOs).
- Use strict types, field constraints (e.g. upload size, score 0–100), and `model_config` with sensible defaults; parse Gemini JSON into these models and treat validation failure as data to repair once, then error — never pass raw LLM dicts downstream.
- Keep DB ORM models separate from API schemas; map explicitly. Never return ORM objects directly.

## Async programming
- Handlers that only do DB/validation work can be sync-fast; do NOT block the event loop with CPU work (PyMuPDF/python-docx/ReportLab) or long HTTP calls — offload to a threadpool (`run_in_threadpool`) or keep the endpoint `def` (FastAPI runs sync endpoints in a threadpool automatically).
- Gemini calls: use the async client or threadpool; set explicit timeouts. Streaming chat uses SSE (`StreamingResponse` with `text/event-stream`), emitting reply deltas then a final structured payload.
- Never use `asyncio.sleep` hacks or blocking `time.sleep` in async handlers.

## File uploads
- Accept via `UploadFile`; validate extension allowlist + content-type + magic bytes + size cap (see security-engineering skill); write via `utils/file_storage.py` to a UUID filename under `storage/uploads/<project_id>/`. Originals are immutable.
- Read uploads in chunks; never load unbounded files into memory.
- Corrupt/empty documents → typed errors (below), HTTP 422/400 with safe messages — never a 500 stack trace to the client.

## Exception handling
- Single typed hierarchy in `utils/errors.py` (e.g. `AppError` subclasses: `ValidationFailure`, `UnsupportedDocument`, `PageCountOverflow`, `GeminiUnavailable`). Register one handler in `main.py` mapping them to `{code, message}` user-safe responses; log details server-side with project-scoped context, never secrets or document text.
- Catch library exceptions at service boundaries (parser, renderer, Gemini client) and translate them; let programming errors surface loudly in tests.
- No bare `except:` and no swallowing exceptions silently.

## Common mistakes to avoid
- Hardcoding settings/keys in code (config comes from env; `.env.example` documents names only).
- Business logic, SQL, or document manipulation inside route handlers.
- Returning `{"error": str(e)}` with raw exception text, file paths, or keys.
- `async def` handlers doing blocking file/CPU work directly.
- Dependencies added without pinning in `requirements.txt` and noting why.

## Quality checklist
- [ ] `GET /api/v1/health` works; OpenAPI shows every endpoint with response schemas.
- [ ] Upload endpoint rejects wrong type/oversize/corrupt files with safe 4xx messages.
- [ ] No secrets in code, responses, or logs; settings load from environment.
- [ ] Blocking work offloaded; Gemini/SSE endpoints have timeouts and error paths.
- [ ] `pytest` API tests pass for the touched endpoints (run evidence reported honestly).
