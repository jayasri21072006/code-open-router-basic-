---
name: api-integration
description: Use when connecting frontend↔backend or designing API contracts — REST patterns, versioned endpoints, SSE chat streaming, contract changes, auth-readiness, and error mapping.
---

# API Integration — Contracts Between Frontend, Backend & Future Android

## When to use
Defining/changing endpoints in `backend/routes/`, the frontend client in `frontend/src/services/api.ts`, or reviewing integration between them.

## Contract principles
- **Versioned REST:** everything under `/api/v1`; breaking changes bump the version, additive changes (new optional fields) are safe. OpenAPI (FastAPI-generated) is the published contract — frontend types mirror `backend/models/schemas.py`, never hand-invented shapes.
- **Resource-shaped endpoints:** projects, documents, analysis, chat, generation. Example surface: `POST /projects`, `GET /projects/{id}`, `POST /projects/{id}/resume` (multipart), `POST /projects/{id}/jd`, `GET /projects/{id}/analysis`, `POST /projects/{id}/chat` (SSE), `POST /projects/{id}/generate`, `GET /downloads/{token}`.
- Stateless server-side sessions: state lives in DB/storage keyed by `project_id`; no cookie-session or server-memory assumptions, so a future Android client works against the same API.

## Request/response discipline
- Every endpoint declares Pydantic request/response models; responses use stable field names and explicit nullability. IDs are server-generated UUIDs; filenames/paths never come from clients.
- Multipart uploads: validate in `file_storage` (type/size/magic), return the created document + parsed preview data in one response model.
- Chat: POST returns an SSE stream (`text/event-stream`): token deltas → final structured payload (`EditPlan`, validation state). Errors mid-stream arrive as typed error events, not broken JSON.
- Downloads: short-lived per-file tokens (`/downloads/{token}`), expiring, scoped to one generated file; preview endpoint serves the identical PDF artifact inline.

## Error contract
- One error shape everywhere: `{ code, message }` (+ optional field details), mapped from the typed `AppError` hierarchy. Status codes semantic: 400 validation/correctable, 404 missing project/file, 413 oversize, 422 unprocessable document, 429 quota/rate, 502/503 upstream Gemini/renderer failures.
- User-safe messages only: no stack traces, file paths, SQL, or keys. Frontend renders `message` and offers retry where the code supports it.
- Frontend must handle every code path it can trigger: upload rejected, analysis missing (no JD yet), Gemini unavailable, one-page overflow ask-user state, unverified-DOCX label.

## Authentication (readiness, not v1 scope)
- v1 is local/no-auth, but the contract must be auth-ready: `user_id` reserved on project rows, no endpoint assumes ambient identity, tokens (when added) travel in `Authorization` headers — never in URLs except the deliberate short-lived download tokens.
- Never design an endpoint that cannot be ownership-checked later.

## Change management
- Changing a schema = update `schemas.py` + OpenAPI + frontend `types/` + `api.ts` + tests, in the same change. Note breaking changes in `ARCHITECTURE.md` ADR.
- Prefer additive evolution: new optional fields, new endpoints; deprecate before removing.

## Common mistakes to avoid
- Business logic or file handling in the frontend client; ad-hoc `fetch` calls outside `api.ts`.
- Returning ORM objects, raw dicts from Gemini, or filesystem paths in responses.
- HTML/scraping-style coupling or session cookies that block a mobile client.
- Silent contract drift: frontend tolerating missing fields with fallbacks that mask backend bugs.
- Long-lived public download URLs for personal documents.

## Quality checklist
- [ ] OpenAPI matches implementation; frontend types verified against `schemas.py`.
- [ ] All endpoints return declared response models; error shape consistent across routes.
- [ ] SSE chat: deltas + final payload + error event all handled by the client.
- [ ] Upload/preview/download round-trip tested end-to-end (Task 10 gate).
- [ ] No secrets/paths in responses; download tokens expire and are single-file scoped.
