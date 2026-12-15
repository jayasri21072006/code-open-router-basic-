---
name: docx-formatting
description: Use when editing DOCX resumes with python-docx — run-preserving edits, style/font/margin/table preservation, section-level modifications, and layout metadata capture.
---

# DOCX Formatting — In-Place Editing with Style Preservation

## When to use
`backend/document_engine/docx_editor.py`, DOCX paths of `resume_parser.py`, and `layout_preserver.py`.

## Recommended tools
- **python-docx** — primary editor/parser: paragraphs, runs, tables, sections (margins/page setup), styles, headers/footers.
- Direct OOXML (`zipfile` + XML in `word/document.xml`) — fallback for structures python-docx cannot reach (see limitations).
- LibreOffice headless — rendering DOCX→PDF for preview/page-count (see document-validation skill); ReportLab fallback path is separate.

## Core editing principle: edit the original in place, at run level
Work on a COPY (originals in `storage/uploads/<project_id>/` are immutable). To replace text in a paragraph without destroying formatting:
1. Locate the target paragraph/cell by the stable indices recorded at parse time (paragraph index / table+cell coordinates), re-validated against expected current text where possible.
2. Put the new text into the FIRST run (keeping that run's font, size, bold/italic, colour) and clear the remaining runs' text — or merge runs that share identical style. Never create a new paragraph with default styles to "replace" an old one.
3. For partial-phrase replacements inside a run, edit only that run's text; preserve `run.bold/italic/underline/font.name/font.size` untouched.
4. Tables: edit cell paragraphs/runs in place; preserve cell shading, borders, column widths, and table style. Never rebuild a table from scratch to change one cell.
5. Sections/margins: read `section.page_width/page_height/top_margin/...` at parse time and leave them alone unless the one-page optimiser explicitly adjusts spacing/margins within floors.

## Parsing & layout capture
- Record per section: paragraph indices, run styles (font name/size/bold/italic), paragraph alignment, spacing (`space_before/after`, `line_spacing`), bullet/numbering presence, table coordinates.
- Headers/footers: `section.header.paragraphs` / `footer` are separate parts — include them in parse/edit scope (contact info often lives there) and never drop them.
- Styles: prefer reading named styles (`paragraph.style`) and run-level overrides; reconstruction (PDF input) replays captured values via `layout_preserver.py`.

## Section-level editing
- All edits arrive as validated `EditPlan`s (section, action, new_text). Map section → recorded locations; if a planned location no longer matches (document changed since parse), fail that edit loudly instead of editing the wrong paragraph.
- Bullets: preserve list formatting by editing the text runs inside the existing list paragraph; adding a bullet means cloning the paragraph XML structure, not typing "• " as text.

## Known limitations (state them, don't hide them)
- Text inside **text boxes/shapes, SmartArt, and some field codes is not reachable via python-docx**. Detect at parse time (scan document XML for `w:txbxContent` etc.), warn the user which parts are view-only, and only then consider XML-level fallback.
- Exact Word pagination cannot be read from python-docx — page counts require rendering (document-validation skill).

## Common mistakes to avoid
- `paragraph.text = new_text` (destroys run formatting — the #1 python-docx bug).
- Clearing and rebuilding paragraphs/tables with default styles "because it looks similar".
- Editing the uploaded original instead of a versioned copy.
- Losing headers/footers, section breaks, or table styles during save.
- Applying length-changing rewrites without re-checking one-page fit afterwards.

## Quality checklist
- [ ] Fixture tests: before/after style diff shows fonts, sizes, bold/italic, alignment, margins unchanged outside edited runs.
- [ ] Table-cell and header/footer edits verified on fixtures.
- [ ] Original file byte-identical after edits (work happens on copies); each applied plan creates a new version.
- [ ] Text-box/unreachable content detected and messaged to the user at parse time.
- [ ] Post-edit one-page validation runs before any output is offered for download.
