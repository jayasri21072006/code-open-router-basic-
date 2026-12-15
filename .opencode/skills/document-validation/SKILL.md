---
name: document-validation
description: Use when validating generated resumes — exactly-one-page checks for PDF/DOCX, overflow optimisation, readability floors, and PDF↔DOCX content consistency.
---

# Document Validation — One-Page Guarantee & Output Integrity

## When to use
`backend/document_engine/document_validator.py`, `document_generator.py` optimisation loop, and generation tests.

## The invariant
No artifact is offered as "final" unless: PDF is exactly 1 page AND DOCX is exactly 1 page (verified, or explicitly labelled unverified — see below), content is complete, and readability floors hold. Validation failure blocks download tokens; it never silently degrades the document.

## Page counting — know what each format allows
- **PDF:** `len(PyMuPDF.open(path))` — exact. Use for candidates and finals.
- **DOCX:** python-docx cannot paginate. Page count requires RENDERING: convert with LibreOffice headless (`soffice --headless --convert-to pdf`) and count the PDF pages. If LibreOffice is unavailable (check at startup, report in `/health`), DOCX page count is **unverified** — label it as such in API/UI; never guess or fake it. ReportLab fallback PDFs are generated content, not a DOCX render, so they don't verify DOCX pagination.
- Word vs LibreOffice pagination can differ by a line or two. Keep a safety margin: optimise to ≲97% page fill rather than exactly-full, and re-verify the final candidate, not an earlier draft.

## Overflow optimisation loop (ordered, bounded)
1. Measure: pages > 1? Identify overflow amount and longest sections.
2. Tighten spacing first: paragraph `space_before/after`, line spacing — down to floors (line spacing ≥ 1.0).
3. Reduce margins next: to a sane floor (~0.4 in), respecting the original design as far as possible.
4. Shorten content next: request a Gemini rewrite of the longest LOW-priority bullets under an explicit word budget, facts preserved + guardrail-checked. Deterministic path must also exist (spacing/margins alone) for keyless operation.
5. Still overflowing → STOP and ask the user what to shorten (name the candidate sections). Never delete important information without permission.
Hard readability floors throughout: body font ≥ 9.5pt (headings proportional), no global shrink-to-fit, no font substitution that changes design identity.

## Consistency checks (PDF ≡ DOCX)
- Extract text from both outputs (PyMuPDF for PDF, python-docx for DOCX) and compare normalised content: same sections, same final texts, no missing/extra lines beyond whitespace/bullet-glyph differences.
- Integrity: files open without repair warnings, no zero-byte/truncated outputs, fonts embedded or standard-family as designed, images intact (count/shape comparison where applicable).
- Layout comparison: spot-check section order and heading styles match the approved version; in tests, assert style attributes outside edited runs are unchanged (see docx-formatting skill).

## Overflow detection signals
- Page count > 1 (primary), text extending past bottom margin in rendered PDF, table split across pages, footer colliding with body.
- Estimate before rendering when possible: sum paragraph heights from font size × line spacing + spacing, vs available frame height — use as an early warning, rendering as ground truth.

## Common mistakes to avoid
- Claiming DOCX is one page based on python-docx data or word-count estimates.
- Shrinking all fonts below readability, or deleting sections, to "pass" the check.
- Validating a candidate then tweaking content and shipping without re-validating.
- PDF and DOCX generated from different versions/texts.
- Treating LibreOffice absence as a reason to silently skip validation instead of labelling it.

## Quality checklist
- [ ] Final PDF page count == 1 via PyMuPDF on every fixture; DOCX verified via render or explicitly "unverified" in API/UI.
- [ ] Oversized fixture exercises the full loop including the ask-user path; font floor never breached (assert min body size in tests).
- [ ] PDF≡DOCX text-equivalence test passes; no critical section missing in either.
- [ ] Downloads issue only after validation passes (or explicit user acceptance of the unverified/overflow state).
- [ ] Validation results (pages, method, floors respected) stored with the generated-file record.
