---
name: software-architecture
description: Use when designing or reviewing AI Resume Architect system structure, module boundaries, SOLID/OOP design, or scalability decisions before implementation.
---

# Software Architecture — AI Resume Architect

## When to use
Designing modules, reviewing a proposed design, deciding agent-vs-service, or judging whether a change breaks a boundary in `ARCHITECTURE.md`.

## Core structure (do not blur these boundaries)
- `frontend/` — presentation + typed API client only. No business rules, no scoring, no document logic.
- `backend/routes/` — HTTP only: parse request, call one service/agent, map errors. No business logic in route handlers.
- `backend/agents/` — the ONE LLM-driven orchestrator (`conversation_agent.py`): context assembly, intent, `EditPlan` emission.
- `backend/services/` — deterministic/testable services: `gemini_service` (sole Gemini owner), `resume_parser`, `jd_parser`, `resume_analyzer`, `document_generator`.
- `backend/document_engine/` — all byte-level document work: `docx_editor`, `pdf_editor`, `layout_preserver`, `document_validator`.
- `backend/models/` — Pydantic schemas (`schemas.py`), SQLAlchemy ORM (`orm_models.py`), session/engine (`database.py`). Schemas are the contract between layers.
- `backend/utils/` — cross-cutting only (`file_storage`, `errors`). If it knows about resumes, it does not belong here.

## Principles applied here
- **SOLID, pragmatically:** Single Responsibility per service (parser parses, analyzer scores, validator counts pages); Depend on Abstractions at seams that need testing (inject a fake Gemini client; inject a page-counter/renderer); Open/Closed via new services for new formats, not edits to existing ones; Interface Segregation — route DTOs expose only what the UI needs; Dependency Inversion — `document_generator` depends on editor/validator interfaces, not concrete libraries.
- **OOP where it earns its keep:** Document editors as classes encapsulating an opened document (`DocxEditor(doc_path)` with `apply(plan)`), not god-functions with file handles everywhere. Avoid OOP ceremony for pure functions (scoring arithmetic, text normalisation).
- **Composition over agent swarms:** Deterministic pipelines are services with `input → output` contracts. Only conversational interpretation is an agent. Never let an LLM decide page counts, scores, or file paths.

## Design patterns used in this project
- **Ports & adapters:** `GeminiService` interface (fake in tests, real client in prod); renderer interface (LibreOffice vs ReportLab) behind `document_generator`.
- **Repository-ish access:** routes/services go through `models/database.py` sessions; no SQL strings scattered in services.
- **Strategy:** per-format strategies selected by input type — DOCX in-place editor vs PDF reconstruction editor; one-page optimiser steps as ordered strategies (§6.3 of ARCHITECTURE.md).
- **Pipeline:** upload → validate → parse → analyse → edit → generate → validate, each stage typed and independently testable.

## Scalability rules
- Keep the API stateless per request: all session state in DB/storage keyed by `project_id`, so workers can be added later and Android can consume `/api/v1` unchanged.
- Synchronous-in-v1, async-ready: long jobs (rendering, Gemini) go through service functions that can move to a task queue without route changes.
- Storage is path-based under `storage/<kind>/<project_id>/`; swapping to S3 later touches only `file_storage.py`.
- `DATABASE_URL` from day one: SQLite locally, PostgreSQL in production, same SQLAlchemy models.

## Common mistakes to avoid
- Business logic leaking into FastAPI route handlers or React components.
- A "helper" service that parses AND scores AND writes files.
- Circular imports between `services/` and `document_engine/` (engine must not import services; services orchestrate engine).
- Designing for hypothetical scale (microservices, event buses) before the monolith works.
- Letting the frontend recompute scores or validity that the backend owns.

## Quality checklist
- [ ] Every new module has one responsibility and a stated owner agent.
- [ ] New cross-module interaction goes through a schema in `models/schemas.py`.
- [ ] No circular imports; dependencies point inward (routes → services/agents → engine/models/utils).
- [ ] Each external system (Gemini, LibreOffice, filesystem, DB) is isolatable behind one module.
- [ ] The change is recorded in `ARCHITECTURE.md` (and an ADR entry if it reverses a prior decision).
