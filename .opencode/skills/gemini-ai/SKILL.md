---
name: gemini-ai
description: Use when integrating Google Gemini — prompts, structured JSON outputs, token/context budgeting, streaming, error handling, and server-side API-key management.
---

# Gemini AI Integration — AI Resume Architect

## When to use
Work on `backend/services/gemini_service.py`, prompts, structured outputs, or any Gemini-backed feature (JD enrichment, rewrites, conversational edits).

## Non-negotiable rules for this project
- Gemini is called ONLY from the backend (`gemini_service.py` is the sole owner of the client). The key comes from the environment (`GEMINI_API_KEY`); it never appears in frontend code, responses, logs, or prompts.
- Gemini never invents resume facts (experience, education, skills, metrics). Prompts must state: use ONLY facts in the provided resume/JD/user messages; if unsure, say so or ask.
- Deterministic work stays deterministic: parsing geometry, skill-overlap scoring, and page counting are code, not LLM calls.

## Structured JSON responses
- Request structured output (e.g. `response_mime_type="application/json"` with a JSON schema / response schema where the SDK supports it) for anything machine-consumed: JD enrichment, `EditPlan`, rewrites with metadata.
- Validate every response into the Pydantic models in `backend/models/schemas.py` before use. On validation failure: one bounded repair retry (send the validation error back, ask for corrected JSON), then fail with a typed `GeminiUnavailable`/parse error — never pass raw text downstream pretending it parsed.
- Keep schemas tight: required fields, enums for actions (`replace|append|emphasize`), length limits on `new_text`. Reject unknown/extra actions.

## Prompt engineering (project-specific)
- System instruction = role + rules: conversational resume editor; factual grounding; explain changes briefly; ask clarifying questions instead of guessing; never claim an official ATS score.
- User payload per turn = compact structured context: current `ParsedResume` (or the relevant sections only), `ParsedJD`, latest `AnalysisReport`, last N turns. Section-scoped payloads save tokens and reduce cross-section contamination.
- Rewrites: give an explicit word/character budget and "preserve all names, dates, numbers, employers" constraints; post-validate (see conversational-agents skill).

## Token & context management
- Budget the context: structured state + recent turns first; summarise older turns into a short running summary stored with the project instead of replaying full history forever.
- Truncate low-priority sections before truncating facts the user is editing. Never silently drop the section being edited.
- Log token usage per call server-side (counts only, no document text) to catch runaway prompts early.

## API error handling
- Classify failures: quota/rate-limit (429), auth (401/403 — config problem, surface clearly), timeout/network, malformed output. Map each to a typed error with a user-safe message; retry only transient ones, with backoff, bounded attempts.
- Timeouts on every call; streaming endpoints must emit an error event instead of hanging.
- The app must degrade honestly without Gemini: parsing/matching (deterministic parts) still work; chat/edit actions show "AI unavailable" rather than faking a reply.

## Testing
- Unit-test `gemini_service` with an injected fake client: schema validation, repair-retry, timeout/quota mapping. Tests must pass with no key and no network.
- Live calls are a manual/smoke gate only, reported as live-vs-mocked honestly.

## Common mistakes to avoid
- Calling Gemini from routes/services ad hoc instead of through `gemini_service`.
- Free-text parsing ("find the JSON in the reply") instead of structured output + schema validation.
- Putting the API key in `.env.example` with a real value, in code, or in logs.
- Infinite retries, no timeouts, or swallowing quota errors as empty replies.
- Asking the model to compute the compatibility score or page count.

## Quality checklist
- [ ] All Gemini calls go through `gemini_service`; key is env-only, absent from frontend/logs.
- [ ] Every machine-consumed response validated into Pydantic schemas; one repair retry max.
- [ ] Prompts enforce source-facts-only and include section-scoped context + token budget.
- [ ] 429/timeout/malformed paths tested with fakes; user sees safe, honest errors.
- [ ] App remains usable (non-AI features) with no key configured.
