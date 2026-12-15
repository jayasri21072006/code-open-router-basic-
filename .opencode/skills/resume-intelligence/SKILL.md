---
name: resume-intelligence
description: Use when implementing resume/JD understanding — section extraction, skill extraction, resume-JD matching, explainable compatibility scoring, ATS keyword guidance, and factual rewriting.
---

# Resume Intelligence — Parsing Concepts, Matching & Factual Rewriting

## When to use
Work touching `resume_parser.py` (concepts), `jd_parser.py`, `resume_analyzer.py`, or any prompt that rewrites resume content.

## Structured representation first
Everything downstream consumes typed models, not raw text (`backend/models/schemas.py`):
- `ParsedResume`: personal info, summary, grouped skills, education, experience, internships, projects, certifications, achievements, publications — each section keeping its source location (DOCX paragraph/cell indices or PDF page/rects) so edits can be applied back.
- `ParsedJD`: title, required skills, preferred skills, experience requirements, responsibilities, qualifications, keywords, raw text.
If a section can't be located in the source, it doesn't exist for editing purposes.

## Skill extraction
- Normalise aliases before comparing ("ML"→Machine Learning, "JS"→JavaScript, "Postgres"→PostgreSQL) via a maintained alias map in the analyzer; extraction is case-insensitive and boundary-aware (don't match "Java" inside "JavaScript" as a separate hit unless both are genuinely claimed).
- Distinguish claimed vs merely mentioned: a skill counts only if it appears in skills/projects/experience sections of the resume, not in a stray sentence or the JD boilerplate pasted into the resume.
- Deterministic lexicon extraction first (testable offline); Gemini enrichment is optional and must return the same schema, validated.

## Resume–JD matching & scoring
- Report components, not just a number: matched skills (required/preferred separately), missing required skills, relevant projects/experience (with the JD requirement each maps to), keyword gaps, concrete suggestions.
- Compatibility score = transparent weighted heuristic (required-skill coverage weighted above preferred/keyword presence), computed in code with weights visible in one place. Return the breakdown with the score; label it a compatibility estimate — NEVER an official ATS score (AGENTS.md §6).
- Traceability rule: every matched/missing claim must cite where in the resume/JD it came from (section + snippet). If you can't cite it, don't claim it.

## ATS keyword optimisation (honest version)
-Recommend keywords that are TRUE for the user but under-emphasised (present in projects/experience, absent from skills/summary) and suggest surfacing them.
- Never recommend inserting keywords/flills the resume cannot support. Keyword stuffing suggestions are prohibited.
- Prefer restructuring (move a real project bullet up, surface a real skill) over rewriting facts.

## Factual rewriting & hallucination prevention
- Rewrites may: strengthen action verbs, quantify ONLY with numbers already in source, reorder by JD relevance, tighten wording to fit one page.
- Rewrites may not: add employers, titles, dates, tools, certifications, metrics, team sizes, or outcomes not in the source; upgrade "helped with" to "led" unless source supports ownership.
- Enforce with the deterministic guardrail (see conversational-agents skill): new numbers/dates/proper nouns/skills in output must exist in source facts, else the edit is rejected/flagged.
- When the user asks to add something unverifiable ("say I know Kubernetes"), refuse to fabricate; offer to add it only if they supply the experience, or to phrase existing adjacent experience accurately.

## JD analysis specifics
- Separate required vs preferred vs responsibilities vs qualifications — conflating them produces useless matching.
- Extract experience level and must-have tools explicitly; capture exact keyword phrases employers use ("CI/CD", "REST APIs") alongside normalised skills.

## Common mistakes to avoid
- Scoring with the LLM (non-deterministic, unauditable) instead of code.
- Claiming a missing skill is "close enough" and silently counting it as matched.
- Rewriting from memory of the conversation instead of the structured source sections.
- Presenting the compatibility estimate as an ATS score or a hiring probability.
- Losing section provenance during parsing, making later edits impossible.

## Quality checklist
- [ ] ParsedResume/ParsedJD schemas validate on all fixtures; provenance (section location) retained.
- [ ] Matching fixtures: known matched/missing sets and score ranges pass deterministically.
- [ ] Every report claim is citable to a resume/JD section; score breakdown sums to the headline score.
- [ ] Hallucinating mock rewrites are blocked by guardrails in tests.
- [ ] No fabricated skills/keywords ever suggested; missing facts → ask user or omit.
