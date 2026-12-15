"""Shared pytest fixtures for AI Resume Architect (Task 11 QA).

Isolation: one throwaway SQLite DB + storage dir per test (tmp_path) via the
``create_app(Settings(...))`` factory. No live Gemini: chat tests monkeypatch
``ConversationAgent.handle_turn``; the settings carry a dummy non-empty key
string so ``gemini_configured`` health is True offline (the key is never used
to call the network — monkeypatched handle_turn means GeminiService is
constructed but never invoked).

Fixture builders generate a minimal styled DOCX (python-docx) and a matching
text PDF (PyMuPDF) plus JD text — no binary fixtures are checked in by hand.
A session fixture also materialises ``tests/fixtures/resume.{docx,pdf}`` and
``tests/fixtures/jd.txt`` for the Playwright specs in ``tests/e2e/``.
"""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

import pytest
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt

from backend.config import Settings
from backend.main import create_app

# ---------------------------------------------------------------------------
# Fixture content (known-answer text shared by DOCX + PDF builders)
# ---------------------------------------------------------------------------

RESUME_NAME = "Priya Sharma"
RESUME_EMAIL = "priya.sharma@example.com"
RESUME_PHONE = "+91 98765 43210"
RESUME_LOCATION = "Bengaluru, India"
RESUME_SUMMARY = (
    "Software engineer with 3 years of experience building Python data "
    "pipelines and FastAPI services for analytics teams."
)
RESUME_SKILLS_TEXT = "Python, SQL, Machine Learning, Generative AI, FastAPI, Docker"
RESUME_SKILLS = ["Python", "SQL", "Machine Learning", "Generative AI", "FastAPI", "Docker"]
RESUME_JOB_TITLE = "Software Engineer"
RESUME_COMPANY = "ExampleCorp"
RESUME_JOB_DATES = "2022 - Present"
RESUME_BULLETS = [
    "Built Python data pipelines that processed weekly analytics extracts for internal reporting.",
    "Developed FastAPI endpoints backed by SQL queries for dashboard data.",
    "Wrote unit tests for the Machine Learning scoring service used by analysts.",
]
RESUME_PROJECT_NAME = "Resume Quality Checker"
RESUME_PROJECT_TEXT = (
    "Built a Python tool that scores resume sections against a job description "
    "and highlights missing keywords."
)
RESUME_EDUCATION = "B.Tech in Computer Science, Example University (2018 - 2022)"
RESUME_CERTIFICATION = "AWS Certified Cloud Practitioner (2023)"

JD_TEXT = """Machine Learning Engineer

We are hiring a Machine Learning Engineer to build data-driven products.

Required skills: Python, SQL, Machine Learning, Generative AI
Preferred skills: Docker, Kubernetes

Experience requirements: 3+ years of experience with Python and SQL.

Responsibilities:
- Build Machine Learning pipelines in Python
- Write SQL queries for analysis
- Ship Generative AI features with FastAPI

Qualifications:
- Bachelor's degree in Computer Science or a related field
- Experience with Python, SQL and Machine Learning
"""

JD_TITLE = "Machine Learning Engineer"


# ---------------------------------------------------------------------------
# Builders
# ---------------------------------------------------------------------------


def _styled_docx() -> Document:
    doc = Document()
    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)
    for section in doc.sections:
        section.top_margin = Inches(0.6)
        section.bottom_margin = Inches(0.6)
        section.left_margin = Inches(0.7)
        section.right_margin = Inches(0.7)
    return doc


def _add_heading(doc: Document, text: str, size: int = 13) -> None:
    para = doc.add_paragraph()
    run = para.add_run(text)
    run.bold = True
    run.font.size = Pt(size)
    run.font.name = "Calibri"
    para.paragraph_format.space_before = Pt(10)
    para.paragraph_format.space_after = Pt(4)


def _add_body(doc: Document, text: str, *, bullet: bool = False) -> None:
    para = doc.add_paragraph(style="List Bullet" if bullet else None)
    run = para.add_run(text)
    run.font.size = Pt(11)
    run.font.name = "Calibri"
    para.paragraph_format.space_after = Pt(4)
    return para


def build_resume_docx(path: Path) -> Path:
    """Minimal styled DOCX: name heading, skills, experience bullets,
    education, projects, certifications and a small table."""
    doc = _styled_docx()

    name = doc.add_paragraph()
    name.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = name.add_run(RESUME_NAME)
    run.bold = True
    run.font.size = Pt(18)
    run.font.name = "Calibri"

    contact = doc.add_paragraph()
    contact.alignment = WD_ALIGN_PARAGRAPH.CENTER
    crun = contact.add_run(f"{RESUME_EMAIL} | {RESUME_PHONE} | {RESUME_LOCATION}")
    crun.font.size = Pt(10)
    crun.font.name = "Calibri"

    _add_heading(doc, "Summary")
    _add_body(doc, RESUME_SUMMARY)

    _add_heading(doc, "Technical Skills")
    _add_body(doc, RESUME_SKILLS_TEXT)

    _add_heading(doc, "Experience")
    _add_body(doc, f"{RESUME_JOB_TITLE} at {RESUME_COMPANY} ({RESUME_JOB_DATES})")
    for bullet in RESUME_BULLETS:
        _add_body(doc, bullet, bullet=True)

    _add_heading(doc, "Projects")
    _add_body(doc, RESUME_PROJECT_NAME)
    _add_body(doc, RESUME_PROJECT_TEXT, bullet=True)

    _add_heading(doc, "Education")
    _add_body(doc, RESUME_EDUCATION)

    _add_heading(doc, "Certifications")
    _add_body(doc, RESUME_CERTIFICATION)

    # Small table (layout-preservation / parser robustness fixture element).
    _add_heading(doc, "Languages", size=12)
    table = doc.add_table(rows=2, cols=2)
    table.style = "Light Grid Accent 1"
    cells = table.rows[0].cells
    cells[0].text = "Language"
    cells[1].text = "Proficiency"
    cells = table.rows[1].cells
    cells[0].text = "English"
    cells[1].text = "Fluent"
    for row in table.rows:
        for cell in row.cells:
            for para in cell.paragraphs:
                for r in para.runs:
                    r.font.size = Pt(10)
                    r.font.name = "Calibri"

    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path


def build_resume_pdf(path: Path) -> Path:
    """Matching single-page text PDF built with PyMuPDF (no binary fixture)."""
    import fitz  # PyMuPDF

    doc = fitz.open()
    page = doc.new_page(width=612, height=792)  # US Letter
    x = 50
    y = 56

    def line(text: str, size: float = 11, bold: bool = False, dy: float = 16) -> None:
        nonlocal y
        page.insert_text((x, y), text, fontsize=size, fontname="hebo" if bold else "helv")
        y += dy

    line(RESUME_NAME, size=18, bold=True, dy=22)
    line(f"{RESUME_EMAIL} | {RESUME_PHONE} | {RESUME_LOCATION}", size=10, dy=24)
    line("Summary", size=13, bold=True, dy=18)
    line("Software engineer with 3 years of experience building Python", dy=15)
    line("data pipelines and FastAPI services for analytics teams.", dy=22)
    line("Technical Skills", size=13, bold=True, dy=18)
    line(RESUME_SKILLS_TEXT, dy=22)
    line("Experience", size=13, bold=True, dy=18)
    line(f"{RESUME_JOB_TITLE} at {RESUME_COMPANY} ({RESUME_JOB_DATES})", dy=15)
    import textwrap

    for bullet in RESUME_BULLETS:
        for chunk in textwrap.wrap(f"- {bullet}", width=82) or ["-"]:
            line(chunk, dy=15)
        y += 2
    y += 6
    line("Projects", size=13, bold=True, dy=18)
    line(RESUME_PROJECT_NAME, dy=15)
    line("Built a Python tool that scores resume sections against a job", dy=15)
    line("description and highlights missing keywords.", dy=22)
    line("Education", size=13, bold=True, dy=18)
    line(RESUME_EDUCATION, dy=22)
    line("Certifications", size=13, bold=True, dy=18)
    line(RESUME_CERTIFICATION, dy=22)

    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    doc.close()
    return path


def build_jd_text_file(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(JD_TEXT, encoding="utf-8")
    return path


def build_oversized_docx(path: Path, *, bullet_count: int = 90) -> Path:
    """Deliberately multi-page DOCX (one-page overflow-loop fixture)."""
    doc = _styled_docx()
    name = doc.add_paragraph()
    run = name.add_run(RESUME_NAME)
    run.bold = True
    run.font.size = Pt(18)
    _add_body(doc, f"{RESUME_EMAIL} | {RESUME_PHONE} | {RESUME_LOCATION}")
    _add_heading(doc, "Technical Skills")
    _add_body(doc, RESUME_SKILLS_TEXT)
    _add_heading(doc, "Experience")
    _add_body(doc, f"{RESUME_JOB_TITLE} at {RESUME_COMPANY} ({RESUME_JOB_DATES})")
    for i in range(bullet_count):
        _add_body(
            doc,
            f"Delivered Python and SQL work item {i + 1} for analytics stakeholders "
            "with measurable reporting improvements and thorough testing.",
            bullet=True,
        )
    _add_heading(doc, "Education")
    _add_body(doc, RESUME_EDUCATION)
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path


def build_blank_scanned_pdf(path: Path) -> Path:
    """Image-only PDF (a drawn page with no text layer) — scanned-resume sim."""
    import fitz

    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    # Draw shapes only: no extractable text anywhere.
    page.draw_rect(fitz.Rect(50, 50, 400, 200), fill=(0.85, 0.85, 0.85))
    page.draw_circle(fitz.Point(200, 400), 60, fill=(0.7, 0.7, 0.9))
    for i in range(8):
        page.draw_line(fitz.Point(60, 500 + i * 20), fitz.Point(550, 500 + i * 20))
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    doc.close()
    return path


def build_corrupt_pdf(path: Path) -> Path:
    """PDF magic header followed by garbage (not a readable PDF)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"%PDF-1.7\n" + b"\x00\xffgarbage-not-a-real-pdf" * 16)
    return path


def sha256_of(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# App / client fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def qa_settings(tmp_path: Path) -> Settings:
    return Settings(
        database_url=f"sqlite:///{(tmp_path / 'qa.db').as_posix()}",
        storage_dir=tmp_path / "storage",
        # Dummy key: health boolean only; never used for network calls.
        gemini_api_key="qa-dummy-key-not-real",
        libreoffice_path=None,
    )


@pytest.fixture()
def app(qa_settings: Settings):
    return create_app(qa_settings)


@pytest.fixture()
def client(app):
    from fastapi.testclient import TestClient

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def resume_docx(tmp_path: Path) -> Path:
    return build_resume_docx(tmp_path / "resume.docx")


@pytest.fixture()
def resume_pdf(tmp_path: Path) -> Path:
    return build_resume_pdf(tmp_path / "resume.pdf")


@pytest.fixture()
def jd_txt(tmp_path: Path) -> Path:
    return build_jd_text_file(tmp_path / "jd.txt")


@pytest.fixture(scope="session", autouse=True)
def fixtures_on_disk() -> Path:
    """Materialise browser fixtures under tests/fixtures/ (idempotent)."""
    fixtures_dir = Path(__file__).parent / "fixtures"
    build_resume_docx(fixtures_dir / "resume.docx")
    build_resume_pdf(fixtures_dir / "resume.pdf")
    build_jd_text_file(fixtures_dir / "jd.txt")
    build_corrupt_pdf(fixtures_dir / "corrupt.pdf")
    return fixtures_dir


# ---------------------------------------------------------------------------
# API journey helpers (shared by test modules)
# ---------------------------------------------------------------------------


def create_project(client, title: str = "QA journey project") -> dict:
    resp = client.post("/api/v1/projects", json={"title": title})
    assert resp.status_code == 201, resp.text
    return resp.json()


def upload_resume(client, project_id: str, path: Path) -> dict:
    media = (
        "application/pdf"
        if path.suffix.lower() == ".pdf"
        else "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    with path.open("rb") as fh:
        resp = client.post(
            f"/api/v1/projects/{project_id}/documents/resume",
            files={"file": (path.name, fh, media)},
        )
    assert resp.status_code == 201, resp.text
    return resp.json()


def upload_jd_file(client, project_id: str, path: Path) -> dict:
    media = "text/plain" if path.suffix.lower() == ".txt" else "application/pdf"
    with path.open("rb") as fh:
        resp = client.post(
            f"/api/v1/projects/{project_id}/documents/jd",
            files={"file": (path.name, fh, media)},
        )
    assert resp.status_code == 201, resp.text
    return resp.json()


def submit_jd_text(client, project_id: str, text: str = JD_TEXT) -> dict:
    resp = client.post(
        f"/api/v1/projects/{project_id}/jd/text",
        json={"title": JD_TITLE, "raw_text": text},
    )
    assert resp.status_code == 201, resp.text
    return resp.json()


def skill_names(matched_skills) -> list[str]:
    """Normalise analyzer matched_skills (objects or strings) to names."""
    names: list[str] = []
    for item in matched_skills or []:
        if isinstance(item, dict):
            names.append(str(item.get("skill") or item.get("name") or ""))
        else:
            names.append(str(item))
    return [n for n in names if n]


def new_client_message_id() -> str:
    return str(uuid.uuid4())
