"""Direct parser tests (Task 03 contract, QA regression): known fixtures
must yield the expected sections, personal info, skills and internal
layout indices/spans (public API strips layout; parser output keeps it).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from docx import Document

from backend.services.resume_parser import (
    parse_resume,
    parse_resume_docx,
    parse_resume_pdf,
)
from tests.conftest import (
    RESUME_BULLETS,
    RESUME_COMPANY,
    RESUME_EMAIL,
    RESUME_NAME,
    RESUME_SKILLS,
)


def _assert_common(parsed: dict) -> None:
    assert parsed["personal_info"]["full_name"] == RESUME_NAME
    assert parsed["personal_info"]["email"] == RESUME_EMAIL
    assert parsed["personal_info"]["phone"]
    skill_items = [i for g in parsed["skills"] for i in g["items"]]
    for skill in RESUME_SKILLS:
        assert skill in skill_items, f"missing skill {skill!r} in {skill_items}"
    assert parsed["summary"] and "Python" in parsed["summary"]

    section_types = [s["section_type"] for s in parsed["sections"]]
    for expected in ("personal_info", "summary", "skills", "experience", "projects", "education"):
        assert expected in section_types, f"section {expected} missing from {section_types}"

    experience = parsed["experience"]
    assert experience, "expected at least one experience entry"
    first = experience[0]
    assert "Software Engineer" in (first.get("job_title") or "")
    assert len(first.get("bullets") or []) == len(RESUME_BULLETS)
    assert parsed["projects"] and "Resume Quality Checker" in parsed["projects"][0]["name"]
    assert parsed["education"], "expected an education entry"
    assert "B.Tech" in (parsed["education"][0].get("degree") or "")
    assert any("AWS" in c.get("name", "") for c in parsed["certifications"])


def test_parse_docx_fixture(resume_docx: Path):
    parsed = parse_resume_docx(resume_docx)
    _assert_common(parsed)
    assert parsed["source_format"] == "docx"
    # Internal layout: every section carries DOCX paragraph indices.
    for section in parsed["sections"]:
        layout = section.get("layout") or {}
        assert layout.get("source_format") == "docx"
        assert isinstance(layout.get("paragraph_indices"), list)
        assert layout["paragraph_indices"], f"no paragraph indices for {section['section_id']}"
    # Skills section layout points at a real paragraph containing Python.
    skills_section = next(s for s in parsed["sections"] if s["section_type"] == "skills")
    doc = Document(str(resume_docx))
    texts = [doc.paragraphs[i].text for i in skills_section["layout"]["paragraph_indices"]]
    assert any("Python" in t for t in texts)
    # Table fixture element is present in the source DOCX.
    assert len(doc.tables) == 1
    assert doc.tables[0].cell(1, 0).text == "English"


def test_parse_pdf_fixture(resume_pdf: Path):
    parsed = parse_resume_pdf(resume_pdf)
    _assert_common(parsed)
    assert parsed["source_format"] == "pdf"
    # Internal layout: PyMuPDF spans with page/bbox/font/size per section.
    for section in parsed["sections"]:
        layout = section.get("layout") or {}
        assert layout.get("source_format") == "pdf"
        spans = layout.get("spans") or []
        assert spans, f"no spans for {section['section_id']}"
        span = spans[0]
        for key in ("page", "text", "font", "size", "bbox"):
            assert key in span
        assert span["page"] == 1
        assert span["bbox"], "span bbox must be present"
    skills_section = next(s for s in parsed["sections"] if s["section_type"] == "skills")
    assert any("Python" in (sp.get("text") or "") for sp in skills_section["layout"]["spans"])


def test_parse_resume_dispatches_by_extension(resume_docx: Path, resume_pdf: Path):
    assert parse_resume(resume_docx)["source_format"] == "docx"
    assert parse_resume(resume_pdf)["source_format"] == "pdf"


def test_parser_rejects_unknown_extension(tmp_path: Path):
    bogus = tmp_path / "resume.txt"
    bogus.write_text("plain text", encoding="utf-8")
    with pytest.raises(Exception):
        parse_resume(bogus)
