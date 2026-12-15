---
name: database-design
description: Use when modelling persistence with SQLAlchemy — SQLite now, PostgreSQL later — schema design for projects, documents, messages, resume versions, and generated files.
---

# Database Design — SQLAlchemy, SQLite → PostgreSQL

## When to use
`backend/models/orm_models.py`, `backend/models/database.py`, schema changes, migrations.

## Stack & configuration
- SQLAlchemy 2.x ORM with declarative models; engine/session created in `database.py` from `DATABASE_URL` env var (default SQLite file for local dev). The same models must run on PostgreSQL unchanged — write portable types (`UUID` stored as string or native with variant, `DateTime(timezone=True)`, JSON columns via SQLAlchemy `JSON` type; avoid SQLite-only or PG-only constructs in models).
- Pydantic schemas (`schemas.py`) are the API/domain shapes; ORM classes are persistence shapes. Map explicitly; never expose ORM objects as API responses.

## Core schema (this project)
- `projects` — id (UUID pk), user_id (nullable, reserved for future auth), title, status, created_at/updated_at.
- `documents` — id, project_id FK, kind (`resume|jd`), original_filename (display only), stored_path/filename (server-generated), content_type, size_bytes, created_at. Originals immutable; paths under `storage/uploads/<project_id>/`.
- `parsed_states` or version columns — store `ParsedResume`/`ParsedJD`/`AnalysisReport` as validated JSON snapshots (JSON column holding the Pydantic model's dump), each tied to its source document/version. JSON snapshots are a deliberate v1 choice: schema evolves with the Pydantic models.
- `messages` — id, project_id FK, role (`user|agent`), content, edit_plan JSON (nullable), created_at, plus a running-summary support: ordering by created_at is the conversation reconstruction source.
- `resume_versions` — id, project_id FK, source_document_id, parsed_resume JSON, edit_history JSON (applied EditPlans), parent_version_id, created_at. Every applied edit creates a version; never mutate history.
- `generated_files` — id, version_id FK, format (`pdf|docx`), stored_path, page_count (nullable when unverified), validation JSON (method, floors, result), created_at. Download tokens verified against rows here (expiry column or short-lived token store).

## Modelling rules
- Foreign keys + indexes on every lookup path the routes actually use (`project_id`, `version_id`, timestamps for message ordering).
- Cascades: deleting a project deletes its rows and (via service layer) its storage folder — DB and filesystem cleanup happen together in `file_storage`/project deletion service.
- Timestamps are timezone-aware UTC; IDs are UUIDs generated server-side.
- No blobs in DB: files live in `storage/` (swap to object storage later via `file_storage` abstraction).

## Session & concurrency discipline
- One session per request/operation via a dependency; commit at service boundary, rollback on error. No global sessions, no sessions held across Gemini calls (do work, persist, then call external APIs where possible).
- SQLite concurrency is limited — keep transactions short; this is another reason the PG path must stay open.

## Migration strategy
- v1: `create_all` for local dev is acceptable ONLY until real user data exists; adopt Alembic before first hosted deployment.
- Rule for schema changes: ORM change + Alembic migration + update Pydantic schemas + fixtures/tests in the same change. JSON-snapshot columns reduce migration pain for `ParsedResume` evolution — version the JSON (`schema_version` field) and migrate lazily on read if needed.
- Never hand-edit a production DB; never store secrets in tables.

## Common mistakes to avoid
- Querying with raw SQL strings scattered through services (use ORM/query builder in the data layer).
- Returning ORM objects from routes or coupling frontend types to table columns.
- Storing uploaded files as BLOBs or trusting client filenames as paths.
- Non-portable types (AUTOINCREMENT assumptions, PG arrays in SQLite) that silently break the PG move.
- Mutating resume_versions in place — history must be append-only.

## Quality checklist
- [ ] `DATABASE_URL` switches SQLite↔PostgreSQL with zero model changes (verified at least by config review; PG smoke test when available).
- [ ] FKs/indexes cover all route queries; project deletion cascades rows + files.
- [ ] Snapshots validate against current Pydantic schemas on read; schema_version present.
- [ ] Unit tests run against a throwaway SQLite DB; no test touches a dev/prod DB file.
- [ ] Migration story documented (Alembic adoption point) in ARCHITECTURE.md.
