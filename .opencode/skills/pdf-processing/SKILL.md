---
name: pdf-processing
description: Use when working with PDF resumes/JDs — text and layout extraction with PyMuPDF/pdfplumber, span geometry, reconstruction strategy, and page-count validation.
---

# PDF Processing — Extraction, Layout & Reconstruction

## When to use
`backend/document_engine/pdf_editor.py`, PDF paths of `resume_parser.py`/`jd_parser.py`, and PDF page counting in `document_validator.py`.

## Recommended tools
- **PyMuPDF (`fitz`)** — primary: `page.get_text("dict")` span-level data (font name, size, flags/bold/italic, bbox, colour), `page.get_text("blocks")`, redaction/insertion APIs, page count via `len(doc)`, rendering to images for previews.
- **pdfplumber** — cross-check word/char geometry and table extraction (`extract_tables`, bounding-box cropping) where PyMuPDF layout is ambiguous.
- ReportLab — only for the reconstruction/fallback render path, never for parsing.

## Extraction workflow
1. Open defensively: catch corrupt/encrypted/password PDFs → typed error. Check page count and extract text per page first; if total text is near-empty, the PDF is likely scanned/image-only → reject with a clear "scanned PDFs not supported" message (no silent empty resume; OCR is out of scope v1).
2. Capture spans, not just strings: for each text span record text, font, size, flags, bbox. This geometry is the layout metadata stored with `ParsedResume` for later reconstruction/editing.
3. Reassemble reading order: sort blocks by (column, y, x). Detect columns by clustering block x0/x1 ranges (two-column resumes: left-column blocks before right-column at same y), then order lines within blocks by y then x.
4. Classify structure heuristically: headings by larger size and/or bold + short line; bullets by bullet glyphs/indent; body by regular size. Feed `resume_parser`'s section classifier with these signals plus keyword matching (EDUCATION, EXPERIENCE, SKILLS…).
5. Cross-check with pdfplumber on fixtures where PyMuPDF order looks wrong (multi-column, tables); prefer the extraction that preserves logical reading order, and encode the reason in tests.

## Reconstruction strategy (PDF input)
- Primary path: rebuild a DOCX mirroring captured fonts, sizes, alignment, margins, and section order, then render the deliverable PDF from that DOCX (LibreOffice or ReportLab fallback). This makes the document editable like a native DOCX.
- In-place PDF text replacement (redact + insert with matched font/size) only for short, length-compatible edits: replacement metrics differ → overflow/gaps are unpredictable. Never use it for rewrites that change length materially.
- Be honest about fidelity: icons, photos, exact graphics, and exotic layouts cannot be perfectly reconstructed. Surface an approximation notice in the UI when reconstruction confidence is low; never claim pixel-identical (AGENTS.md §3A).

## Page-count validation
- PDF output page count = `len(PyMuPDF.open(output))` — exact and cheap. Exactly 1 required for "final".
- Use the same count for intermediate candidates in the one-page optimisation loop.
- For DOCX page counts see the document-validation skill (rendering required).

## Common mistakes to avoid
- Using `extract_text()` flat output and losing font/position data needed for reconstruction.
- Assuming single-column reading order — two-column resumes scramble sections/experience.
- Treating scanned PDFs as empty resumes instead of a clear unsupported-format error.
- Doing in-place PDF replacement for long rewrites and shipping overflowed text.
- Parsing with the same library quirks unchecked: always validate extraction against fixture PDFs with known expected sections/text.

## Quality checklist
- [ ] Fixtures (single-column, two-column, table-heavy, scanned) each produce correct text + section classification or the correct typed rejection.
- [ ] Layout metadata (font/size/bbox per section) is stored and used by reconstruction.
- [ ] Reading order verified: sections and bullets in logical order on every fixture.
- [ ] Page counting via PyMuPDF asserted in tests for generated PDFs.
- [ ] Low-fidelity reconstructions are labelled to the user, never silently shipped as exact.
