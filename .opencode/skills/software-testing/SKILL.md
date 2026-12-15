---
name: software-testing
description: Use when writing or running tests — pytest unit/integration/API tests, mocked Gemini, document fixtures, formatting/one-page assertions, and regression discipline.
---

# Software Testing — Pytest-First Quality Gates

## When to use
Any work in `tests/`, or when verifying a phase/task before calling it done. Owner: qa-engineer (tests only — never edit application code to make a test pass; report defects instead).

## Stack & ground rules
- **pytest** + FastAPI `TestClient` for API tests; fixtures as real sample files where bytes matter. Frontend: component tests (Vitest/Testing Library) once the frontend exists (Phase 7+).
- Tests must run keyless and offline: Gemini is faked via injected client; LibreOffice-dependent checks skip-or-label honestly when the binary is absent (never fake a pass).
- One throwaway SQLite DB per test session (tmp_path); tests never touch dev data or `storage/` real folders — point storage at tmp dirs via config override.
- Determinism: no sleeps, no network, no wall-clock assumptions beyond injected clocks where unavoidable.

## Test pyramid for this project (by phase gate)
1. **Unit:** parser section classification, skill normalisation/matching arithmetic, guardrail fact-checks, one-page optimiser decisions, `file_storage` validation. Known-answer fixtures with exact expected outputs.
2. **Integration:** upload→parse→analyse pipeline on fixture resumes/JDs; DOCX edit→style-diff assertions; PDF reconstruction section-order checks; mocked-Gemini chat turn → validated EditPlan → applied version.
3. **API:** TestClient round-trips per endpoint: happy paths + error contract (bad extension, oversize, corrupt file, missing JD, overflow ask-user state, unverified-DOCX label when LO absent).
4. **Document gates:** generated PDF page count == 1 (PyMuPDF), DOCX verified-by-render or explicitly unverified, PDF↔DOCX text equivalence, fonts ≥ floors, originals byte-identical.
5. **E2E (Phase 8):** full journey upload→JD→match→mocked chat edit→generate→download-bytes, across ≥3 template layouts (simple, table-based, two-column; PDF + DOCX inputs).

## Fixture strategy
- `tests/fixtures/`: small, licence-clean sample resumes/JDs with known contents; each fixture documents its expected sections/skills. Add a fixture whenever a layout/parser bug is found — the failing case becomes the regression test first.
- Formatting regression: compare pre/post style attributes (font, size, bold, margins) programmatically — "looks same in Word" is not a test.

## Reporting discipline (non-negotiable)
- Report exact command run and pass/fail counts; distinguish mocked-Gemini vs live results; list skips with reasons (e.g. LibreOffice absent).
- A red suite blocks the phase gate: fix app code (owning agent) or test (qa) — never weaken an assertion to go green without user/architect agreement recorded.
- Never mark work complete on untested claims (AGENTS.md §14.13).

## Common mistakes to avoid
- Tests that call the real Gemini API or depend on installed LibreOffice without skip logic.
- Asserting only "response 200" for endpoints whose payload contract matters.
- Snapshot-testing whole documents (brittle) instead of asserting the specific properties that matter (pages, sections, styles).
- Editing application code from QA to green a suite.
- Fixtures that are scanned images or oversized binaries bloating the repo.

## Quality checklist
- [ ] Phase gate criteria from DEVELOPMENT_PLAN.md each map to ≥1 automated test (or an explicitly manual, recorded check).
- [ ] `pytest` passes keyless/offline; skips are explained in the report.
- [ ] Document tests assert pages==1, floors, equivalence, and original-immutability.
- [ ] Hallucination/guardrail and upload-security negative tests exist and pass.
- [ ] Defects reported with file/line + reproduction, routed to the owning agent.
