"""One-page validation (AGENTS.md §3B, ARCHITECTURE §6.3): oversized input
must end in the ask-user (shorten_content) state — never silent deletion,
never fonts below the 9.5pt floor. Direct generator calls (document
pipeline contract), plus small-fixture success + equivalence checks.
"""

from __future__ import annotations

from pathlib import Path

from docx import Document

from backend.services.document_generator import generate
from backend.services.resume_parser import parse_resume_docx
from tests.conftest import build_oversized_docx, build_resume_docx

BODY_FLOOR_PT = 9.5


def _min_run_size_pt(path: Path) -> float:
    doc = Document(str(path))
    sizes = [
        run.font.size.pt
        for para in doc.paragraphs
        for run in para.runs
        if run.font.size is not None
    ]
    assert sizes, "expected styled runs in generated DOCX"
    return min(sizes)


def test_oversized_document_needs_input_shorten_content(tmp_path: Path):
    big = build_oversized_docx(tmp_path / "oversized.docx")
    parsed = parse_resume_docx(big)
    # Sanity: fixture really is oversized content.
    assert len(parsed["plain_text"]) > 5000

    outcome = generate(str(big), parsed, str(tmp_path / "out"), allow_unverified=True)

    assert outcome["status"] == "needs_input"
    assert outcome["validation_status"] == "failed"
    assert outcome["required_user_action"] == "shorten_content"
    assert outcome["overflow"], "overflow payload must name longest sections"
    longest = outcome["overflow"]["longest_sections"]
    assert longest and longest[0]["section_type"] == "experience"
    assert longest[0]["word_count"] > 500
    assert "shorten" in (outcome["overflow"]["message"] or "").lower()

    validation = outcome["metadata"]["validation"]
    assert validation["pdf_pages"] > 1
    assert validation["one_page"] is False

    # Readability floor held in candidate metadata ...
    readability = validation["readability"]
    assert readability["floor_ok"] is True
    assert readability["min_body_font_pt"] >= BODY_FLOOR_PT
    assert readability["floor_pt"] == BODY_FLOOR_PT

    # ... and in the actual candidate DOCX bytes (fonts unchanged vs source).
    candidate = next(f["path"] for f in outcome["files"] if f["format"] == "docx")
    assert _min_run_size_pt(Path(candidate)) >= BODY_FLOOR_PT
    assert _min_run_size_pt(Path(candidate)) == _min_run_size_pt(big)


def test_small_document_one_page_pdf_and_equivalence(tmp_path: Path):
    small = build_resume_docx(tmp_path / "small.docx")
    parsed = parse_resume_docx(small)
    outcome = generate(str(small), parsed, str(tmp_path / "out"), allow_unverified=False)

    # No LibreOffice on this host: PDF verified 1 page, DOCX explicitly
    # unverified (never faked as passed) -> accept_unverified gate.
    assert outcome["status"] == "needs_input"
    assert outcome["required_user_action"] == "accept_unverified"
    validation = outcome["metadata"]["validation"]
    assert validation["pdf_pages"] == 1
    assert validation["docx_verified"] is False
    assert validation["readability"]["floor_ok"] is True
    assert validation["readability"]["min_body_font_pt"] >= BODY_FLOOR_PT
    assert validation["equivalence"]["checked"] is True
    assert validation["equivalence"]["equal"] is True

    pdf_file = next(f for f in outcome["files"] if f["format"] == "pdf")
    assert pdf_file["page_count"] == 1
    assert pdf_file["validation_status"] == "passed"
    docx_file = next(f for f in outcome["files"] if f["format"] == "docx")
    assert docx_file["page_count"] is None
    assert docx_file["validation_status"] == "unverified"
