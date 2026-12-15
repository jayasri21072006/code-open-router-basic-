---
name: security-engineering
description: Use when handling uploads, secrets, or personal resume data — file-upload validation, API-key protection, environment variables, privacy, and secure temporary storage.
---

# Security Engineering — Uploads, Secrets & Privacy

## When to use
Anything touching file uploads (`file_storage.py`, upload routes), configuration/secrets, download tokens, or storage of resumes/JDs.

## File upload security (hard rules)
- Allowlist by kind: resume/JD accept PDF/DOCX (and TXT for JD) only. Validate ALL of: extension, declared content-type, and magic bytes (PDF `%PDF-`, DOCX zip `PK`/OOXML parts). Extension alone is never sufficient.
- Size cap enforced while streaming (default 10 MB, `MAX_UPLOAD_MB` env) — abort before writing unbounded data; never load whole uploads into memory unchecked.
- Server-generated UUID filenames inside `storage/<kind>/<project_id>/`. Client-supplied names are display metadata only — never used as paths (kills traversal + overwrite attacks).
- Uploaded files are data, never executed: no shelling out on filenames, no macro/template execution, parsers open in safe modes; handle corrupt/zipped bombs (docx) defensively and convert failures into typed, safe errors.
- Quarantine logic: failed validation deletes the partial file immediately; originals are immutable after acceptance.

## API key & secret protection
- Gemini key lives ONLY in server environment (`.env`, git-ignored; `.env.example` holds names/placeholders only). Never in frontend code/bundles, never in responses/logs/prompts, never committed. `GEMINI_API_KEY` absent → AI features degrade honestly, app still runs.
- Rotate-if-leaked rule: any key pasted into chat, code, or a committed file is treated as compromised — instruct rotation, don't just delete the text.
- Log hygiene: log request IDs, sizes, error codes — never document text, keys, tokens, or absolute sensitive paths in client-facing messages.

## Environment & configuration
- All config via env with safe defaults in `config.py` (`DATABASE_URL`, `MAX_UPLOAD_MB`, `FRONTEND_ORIGIN`, `GEMINI_API_KEY`, download-token TTL). CORS allows only the configured frontend origin — never `*` with credentials.
- `.env` git-ignored and excluded from artifacts; dev/prod values differ by environment, not by code branches.

## Data privacy (resumes are personal data)
- Data minimisation: store only what's needed (original + parsed snapshots + versions + outputs), under per-project folders; project deletion removes rows AND files together.
- External sharing only as requested: resume/JD text goes to Gemini only for user-initiated analysis/editing; never to analytics/telemetry. Prompts/logs must not retain document text beyond the project store.
- Temp files: generated candidates/intermediates go through `file_storage` with lifecycle cleanup (orphan sweep in Phase 8); nothing sensitive in world-readable temp locations.
- Downloads: short-lived, single-file tokens; preview/download endpoints check the token's file+expiry and never accept a raw path from the client.

## Input validation beyond uploads
- Validate every request with Pydantic schemas (types, lengths, enum actions) before service calls; JD pasted text and chat messages are size-capped strings.
- LLM output is untrusted input too: schema-validate, guardrail-fact-check, and length-cap `new_text` before it can touch a document (see conversational-agents skill).
- Errors are user-safe: `{code, message}` with correctable guidance; details server-side only.

## Common mistakes to avoid
- Trusting extension/content-type alone; trusting client filenames as paths; `../` traversal via crafted names.
- API keys in frontend, `.env.example` with real values, keys echoed in error messages/logs.
- `CORS: *`, public permanent download URLs, or path-based file serving.
- Keeping personal documents in temp dirs forever, or deleting DB rows but not files (and vice versa).
- Executing parsers/converters with shell string interpolation from user-controlled input (use argv lists, fixed binary paths).

## Quality checklist
- [ ] Upload tests: bad extension, spoofed MIME/magic, oversize, corrupt PDF/DOCX all rejected safely; partial files cleaned.
- [ ] Grep-able guarantee: no key material in frontend bundle, repo, logs, or responses; `.env` ignored by git.
- [ ] Paths are server-generated UUIDs; traversal attempts in tests fail.
- [ ] Download/preview tokens expire and scope to one file; CORS locked to configured origin.
- [ ] Project deletion removes DB rows + storage folder; orphan cleanup exists.
