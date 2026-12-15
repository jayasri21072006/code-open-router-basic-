"""Resume parsing engine (Phase 2 / Task 03), PDF and DOCX -> ParsedResume dict.

Output shape (plain ``dict``, JSON-serialisable) - ARCHITECTURE.md section
5.1 ``ParsedResume`` plus per-section layout metadata.  Field names inside
``personal_info``/``skills``/... and ``sections[]`` deliberately match the
public ``ParsedResumeResponse`` of ARCH section 9.4 so integration (Task 02
schemas.py, which owns the canonical Pydantic models) can store this dict as
the internal ``parsed_resume_json`` and strip ``layout`` for API responses:

    {
      "source_format": "pdf" | "docx",
      "is_reconstructed": bool,          # True for PDF input (deliverable is
                                         # rebuilt from extracted geometry);
                                         # False for DOCX (original is the
                                         # editing foundation)
      "personal_info": {"full_name": str|None, "email": str|None,
                        "phone": str|None, "location": str|None,
                        "links": [str]},
      "summary": str | None,
      "skills": [{"category": str|None, "items": [str]}],
      "education": [{"institution": str|None, "degree": str|None,
                     "field": str|None, "dates": str|None,
                     "description": str|None}],
      "experience": [{"job_title": str|None, "company": str|None,
                      "dates": str|None, "location": str|None,
                      "bullets": [str]}],
      "internships": [<same shape as experience>],
      "projects": [{"name": str|None, "description": str|None,
                    "technologies": [str], "links": [str], "bullets": [str]}],
      "certifications": [{"name": str, "issuer": str|None,
                          "year_or_dates": str|None}],
      "achievements": [{"title": str, "description": str|None}],
      "publications": [{"title": str, "venue": str|None,
                        "year_or_dates": str|None}],
      # Canonical ordered text blocks. section_type is one of:
      # personal_info|summary|skills|education|experience|internship|
      # projects|certifications|achievements|publications|other
      # section_id = f"{section_type}-{n}" (1-based per type), the stable
      # target later EditPlans refer to. ``text`` excludes the heading line;
      # ``heading`` is that line's text (or None for the implicit first
      # personal-info block before any heading).
      "sections": [{"section_id": str, "section_type": str,
                    "heading": str|None, "text": str, "layout": {...}}],
      "layout": {...},   # DocumentLayout.to_dict() - see document_engine
      "plain_text": str,
      "warnings": [{"code": str, "message": str}],
    }

Per-section ``layout`` (the section -> source map Task 07 edits against):
  * PDF:  {"source_format": "pdf", "extraction_source": ...,
           "pages": [int], "bboxes": [[x0,y0,x1,y1], ...],
           "spans": [PdfSpan.to_dict(), ...],          # content lines only
           "heading_spans": [PdfSpan.to_dict(), ...],  # heading line only
           "fonts": [str], "font_sizes": [float]}
  * DOCX: {"source_format": "docx",
           "paragraph_indices": [int],        # content body paragraph idx
                                              # (heading idx is separate below)
           "heading_paragraph_indices": [int],
           "table_cells": [{"table_index": int, "row": int, "column": int,
                            "cell_paragraph_indices": [int]}],
           "header_refs": [{"section_index": int, "paragraph_index": int}],
           "footer_refs": [...same...],
           "run_styles": [{"paragraph_index": int, "part": str,
                           "table": {...}|None, "style_name": str|None,
                           "runs": [RunLayout.to_dict()]}],
           "paragraph_styles": {"body:<idx>": style_name|None,
                                "table<t>:row<r>:col<c>:p<i>": style_name|None}}

Errors: every failure raises a ``ValueError`` subclass defined in
``document_engine.layout_preserver`` and re-exported here
(``ResumeParseError`` base; ``code`` attributes mirror ARCH section 9.7:
UNSUPPORTED_MEDIA_TYPE / CORRUPT_DOCUMENT / EMPTY_RESUME /
SCANNED_PDF_UNSUPPORTED, plus ENCRYPTED_PDF and DEPENDENCY_MISSING for
integration to map).  Scanned/image-only PDFs are rejected, never returned
as an empty resume (OCR is out of scope for v1).

KNOWN LIMITS (stated, not hidden - AGENTS.md section 3A):
  * DOCX text inside text boxes/shapes is not reachable via python-docx:
    detected at parse time (``w:txbxContent`` scan) and reported as warning
    TEXT_BOX_CONTENT_NOT_EDITABLE; that text is not included in sections.
  * Section/entry structure is heuristic (heading keywords + font/style
    signals).  Exotic layouts can misclassify; the raw ``sections[]`` text
    and layout always retain the extracted lines.  A bare "Languages" /
    "Language Proficiency" heading has no canonical section type and is
    absorbed into the preceding section's raw text, but a table/list under
    such a heading inside a certifications section never emits
    certification entries (see ``_build_certification_entries``);
    "Programming Languages" headings classify as ``skills``.
  * DOCX certification tables are grouped by row (one entry per row);
    PDF tables have no cell structure, so their lines are segmented as
    plain text lines.
  * Truncated PDFs are rejected as CORRUPT_DOCUMENT: PyMuPDF silently
    repairs a missing xref/trailer and recovers partial text, so a
    missing ``%%EOF`` end marker (or implausibly little extracted text)
    is treated as damage rather than returning a partial resume.
  * PDF reconstruction fidelity is Task 07's concern; this parser only
    captures span geometry.  Two-column PDFs get warning
    RECONSTRUCTION_APPROXIMATE.

Dependencies are imported lazily inside the parse functions, so importing
this module (and using ``classify_section_heading`` etc.) works before
python-docx/PyMuPDF/pdfplumber are installed.
"""

from __future__ import annotations

import re
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

try:  # package import (uvicorn backend.main:app)
    from ..document_engine.layout_preserver import (
        CorruptDocumentError,
        DocumentLayout,
        EmptyResumeError,
        EncryptedPdfError,
        LogicalLine,
        MissingDependencyError,
        ParagraphLayout,
        ResumeParseError,
        RunLayout,
        ScannedPdfUnsupportedError,
        SectionPageSetup,
        TableCellLayout,
        TableLayout,
        UnsupportedResumeFormatError,
        strip_bullet_prefix,
    )
    from ..document_engine.pdf_editor import (
        extract_pdf_pages,
        pdf_lines_to_logical_lines,
        pdfplumber_logical_lines,
    )
except ImportError:  # pragma: no cover - direct-module fallback
    from backend.document_engine.layout_preserver import (  # type: ignore
        CorruptDocumentError,
        DocumentLayout,
        EmptyResumeError,
        EncryptedPdfError,
        LogicalLine,
        MissingDependencyError,
        ParagraphLayout,
        ResumeParseError,
        RunLayout,
        ScannedPdfUnsupportedError,
        SectionPageSetup,
        TableCellLayout,
        TableLayout,
        UnsupportedResumeFormatError,
        strip_bullet_prefix,
    )
    from backend.document_engine.pdf_editor import (  # type: ignore
        extract_pdf_pages,
        pdf_lines_to_logical_lines,
        pdfplumber_logical_lines,
    )

__all__ = [
    "parse_resume",
    "parse_resume_pdf",
    "parse_resume_docx",
    "classify_section_heading",
    "SECTION_TYPES",
    # Re-exported error types (canonical definitions in layout_preserver).
    "ResumeParseError",
    "UnsupportedResumeFormatError",
    "CorruptDocumentError",
    "EncryptedPdfError",
    "EmptyResumeError",
    "ScannedPdfUnsupportedError",
    "MissingDependencyError",
]

PathLike = Union[str, Path]

SECTION_TYPES: Tuple[str, ...] = (
    "personal_info",
    "summary",
    "skills",
    "education",
    "experience",
    "internship",
    "projects",
    "certifications",
    "achievements",
    "publications",
    "other",
)

# ---------------------------------------------------------------------------
# Heading classification (keyword + normalisation; font/style evidence is
# applied by the caller in _section_heading_type)
# ---------------------------------------------------------------------------
_HEADING_ALIASES: Dict[str, Tuple[str, ...]] = {
    "personal_info": (
        "personal information", "personal info", "contact information",
        "contact info", "contact details", "contact",
    ),
    "summary": (
        "professional summary", "profile summary", "career summary",
        "executive summary", "about me", "about", "summary", "objective",
        "career objective", "professional profile", "profile",
    ),
    "skills": (
        "technical skills", "skills and expertise", "skills expertise",
        "core competencies", "competencies", "technical expertise",
        "expertise", "tech stack", "technology stack", "technologies",
        "programming languages",
        "skills", "key skills",
    ),
    "education": (
        "educational background", "academic background", "academic history",
        "educational qualifications", "education and qualifications",
        "education",
    ),
    "experience": (
        "work experience", "professional experience", "employment history",
        "work history", "career history", "experience",
    ),
    "internship": (
        "internship experience", "internships", "internship",
        "industrial training",
    ),
    "projects": (
        "personal projects", "selected projects", "key projects",
        "project experience", "projects", "project",
    ),
    "certifications": (
        "courses and certifications", "certifications and courses",
        "certifications", "certificates", "certification", "licenses",
    ),
    "achievements": (
        "notable achievements", "awards and achievements",
        "achievements and awards", "achievements", "accomplishments",
        "awards", "honors", "honours", "distinctions",
    ),
    "publications": (
        "journal publications", "research publications", "publications",
        "publication", "papers",
    ),
}

_ALIAS_TO_TYPE: Dict[str, str] = {
    alias: section_type
    for section_type, aliases in _HEADING_ALIASES.items()
    for alias in aliases
}
# Longest phrases first for substring matching; internship checked before
# experience because "internship experience" contains "experience".
_PHRASE_ALIASES_SORTED: List[Tuple[str, str]] = sorted(
    ((a, t) for a, t in _ALIAS_TO_TYPE.items() if " " in a),
    key=lambda pair: len(pair[0]),
    reverse=True,
)
# Order matters: more specific tokens before generic ones.
_CORE_TOKENS: Tuple[Tuple[str, str], ...] = (
    ("internships", "internship"), ("internship", "internship"),
    ("publications", "publications"), ("publication", "publications"),
    ("certifications", "certifications"), ("certification", "certifications"),
    ("achievements", "achievements"), ("accomplishments", "achievements"),
    ("education", "education"), ("experience", "experience"),
    ("skills", "skills"), ("projects", "projects"), ("project", "projects"),
    ("summary", "summary"), ("objective", "summary"),
    ("competencies", "skills"), ("expertise", "skills"),
)


def _normalize_heading(text: str) -> str:
    normalized = text.strip().lower()
    normalized = normalized.replace("&", " and ")
    normalized = re.sub(r"^\s*\d{1,2}[.)]\s*", "", normalized)
    normalized = normalized.strip(" :#•·-–—")
    normalized = re.sub(r"[^a-z0-9]+", " ", normalized)
    return re.sub(r"\s+", " ", normalized).strip()


def classify_section_heading(text: str) -> Optional[str]:
    """Map a candidate heading line to a canonical section type, or None.

    Conservative by design: only short heading-like text (<= 10 words) is
    classified, by exact alias, then multi-word alias substring (longest
    first), then a single core keyword token.  Callers additionally require
    font/style heading evidence before treating a line as a section break,
    so body sentences containing e.g. "experience" do not split sections.
    """
    if not text or not text.strip():
        return None
    normalized = _normalize_heading(text)
    words = normalized.split()
    if not normalized or len(words) > 8:
        return None
    exact = _ALIAS_TO_TYPE.get(normalized)
    if exact is not None:
        return exact
    for alias, section_type in _PHRASE_ALIASES_SORTED:
        if alias in normalized:
            return section_type
    if len(words) > 5:
        # Single-keyword fallback is only for genuinely short headings;
        # longer lines merely mentioning e.g. "experience" are body text.
        return None
    tokens = set(words)
    for token, section_type in _CORE_TOKENS:
        if token in tokens:
            return section_type
    return None


# ---------------------------------------------------------------------------
# Text-signal regexes / heuristics
# ---------------------------------------------------------------------------
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_URL_RE = re.compile(r"\b(?:https?://|www\.)[^\s<>()\[\]\"']+", re.IGNORECASE)
_KNOWN_DOMAIN_RE = re.compile(
    r"\b(?:linkedin\.com|github\.com|gitlab\.com|bitbucket\.org|kaggle\.com|"
    r"huggingface\.co|x\.com|twitter\.com)/[^\s<>()\[\]\"']*",
    re.IGNORECASE,
)
_PHONE_CANDIDATE_RE = re.compile(r"\+?\d[\d\s().\-]{6,}\d")
_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|"
    r"Dec(?:ember)?)"
)
_DATE_RANGE_RE = re.compile(
    r"(?:\b\d{1,2}/\d{4}\b|\b" + _MONTH + r"\.?\s+\d{4}\b|\b\d{4}\b)"
    r"\s*(?:[-–—]|to)\s*"
    r"(?:\d{1,2}/\d{4}\b|" + _MONTH + r"\.?\s+\d{4}\b|\d{4}\b|Present|Current|Now)",
    re.IGNORECASE,
)
_MONTH_YEAR_RE = re.compile(r"\b" + _MONTH + r"\.?\s+\d{4}\b", re.IGNORECASE)
_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}\b")
_TRAILING_YEAR_RE = re.compile(r"\s*\(?\b(?:19|20)\d{2}\)?\s*$")

_DEGREE_KEYWORDS = (
    "b.tech", "btech", "b.e.", "b.e", "be", "m.tech", "mtech", "m.e.",
    "b.sc", "bsc", "b.s.", "m.sc", "msc", "m.s.", "bachelor", "master",
    "bba", "mba", "b.com", "m.com", "phd", "ph.d", "doctorate", "diploma",
    "associate", "bca", "mca", "b.voc",
)

# Word-boundary degree detection.  Substring matching on _DEGREE_KEYWORDS
# misfired on the bare "be" entry ("Bengaluru", "Berlin" read as degrees)
# and on "master" inside unrelated words; abbreviations are therefore
# matched as whole tokens (optional dots), longer names as word stems.
_DEGREE_RE = re.compile(
    r"\b(?:b\.?tech|m\.?tech|b\.?e\.?|m\.?e\.?|b\.?sc|m\.?sc|b\.?s\.?|m\.?s\.?|"
    r"bachelor|master|bba|mba|b\.?com|m\.?com|ph\.?d|doctorate|diploma|"
    r"associate|bca|mca|b\.?voc)\b",
    re.IGNORECASE,
)


def _has_degree_keyword(text: str) -> bool:
    return bool(_DEGREE_RE.search(text or ""))
_TITLE_KEYWORDS = (
    "engineer", "developer", "manager", "analyst", "scientist", "intern",
    "consultant", "designer", "administrator", "lead", "architect",
    "specialist", "coordinator", "executive", "technician", "programmer",
    "researcher", "teacher", "professor",
)

# Organisation words that mark an education line/part as the institution
# (vs the degree/field part).  Used to stop the institution/field swap on
# lines like "B.Tech in Computer Science, Example University".
_INSTITUTION_RE = re.compile(
    r"\b(?:university|universities|institute|institutes|college|colleges|"
    r"school|schools|polytechnic|academy|seminary|conservatory)\b",
    re.IGNORECASE,
)


def _looks_like_institution(text: str) -> bool:
    return bool(_INSTITUTION_RE.search(text or ""))


def _parse_degree_field(text: str) -> Tuple[Optional[str], Optional[str]]:
    """Split a degree phrase into (degree, field).

    The field is the tail after the *last* " in " when the head still
    contains a degree keyword ("B.Tech in Computer Science" ->
    ("B.Tech", "Computer Science"); "Bachelor of Technology in Computer
    Science" -> ("Bachelor of Technology", "Computer Science")).  Failing
    that, the tail after the last " of " ("Master of Science" ->
    ("Master", "Science")).  Otherwise the whole phrase is the degree.
    """
    cleaned = re.sub(r"\s+", " ", (text or "")).strip(" ,")
    if not cleaned:
        return None, None
    for prep, max_tail_words in (("in", 6), ("of", 3)):
        matches = list(re.finditer(r"\s+" + prep + r"\s+", cleaned, re.IGNORECASE))
        for match in reversed(matches):
            head = cleaned[: match.start()].strip(" ,")
            tail = cleaned[match.end():].strip(" ,")
            if (
                head
                and tail
                and len(tail.split()) <= max_tail_words
                and _has_degree_keyword(head)
            ):
                return head, tail
    return cleaned, None


def _is_mostly_caps(text: str) -> bool:
    alpha = [ch for ch in text if ch.isalpha()]
    if len(alpha) < 2:
        return False
    return sum(1 for ch in alpha if ch.isupper()) / len(alpha) >= 0.8


def _extract_dates(text: str) -> Optional[str]:
    """First date range, else first Month YYYY, else first bare year."""
    match = _DATE_RANGE_RE.search(text)
    if match:
        return re.sub(r"\s+", " ", match.group(0)).strip()
    match = _MONTH_YEAR_RE.search(text)
    if match:
        return match.group(0).strip()
    match = _YEAR_RE.search(text)
    return match.group(0) if match else None


def _strip_dates(text: str) -> str:
    cleaned = _DATE_RANGE_RE.sub("", text)
    cleaned = _MONTH_YEAR_RE.sub("", cleaned)
    cleaned = _YEAR_RE.sub("", cleaned)
    cleaned = re.sub(r"\(\s*\)", "", cleaned)  # empty parens left by "(2023)"
    return re.sub(r"\s+", " ", cleaned).strip(" ,|•·-–—()")


_DATE_ONLY_TOKENS = frozenset({"present", "current", "now"})


def _is_date_only_token(text: str) -> bool:
    """True for a bare ``Present``/``Current``/``Now`` header fragment.

    Such fragments are the tail of a date range ("Jan 2022 - Present")
    and must never become a company, location or title: date ranges are
    stripped before header splitting, and any survivor is dropped here.
    """
    return text.strip(" ,|•·-–—()").lower() in _DATE_ONLY_TOKENS


def _clean_url(token: str) -> str:
    return token.rstrip(".,;:)")


def _extract_links(text: str) -> List[str]:
    links: List[str] = []
    for pattern in (_URL_RE, _KNOWN_DOMAIN_RE):
        for match in pattern.finditer(text):
            url = _clean_url(match.group(0))
            if url and url not in links:
                links.append(url)
    return links


def _extract_phone(text: str) -> Optional[str]:
    for match in _PHONE_CANDIDATE_RE.finditer(text):
        candidate = match.group(0).strip()
        digits = re.sub(r"\D", "", candidate)
        if 7 <= len(digits) <= 15:
            return candidate
    return None


def _split_items(text: str) -> List[str]:
    parts = re.split(r"\s*[,;•·]\s*|\s+\|\s+", text)
    return [part.strip(" .") for part in parts if part.strip(" .")]


# ---------------------------------------------------------------------------
# Section assembly
# ---------------------------------------------------------------------------
class _SectionBuilder:
    __slots__ = ("section_type", "heading", "heading_line", "lines")

    def __init__(
        self,
        section_type: str,
        heading: Optional[str] = None,
        heading_line: Optional[LogicalLine] = None,
    ) -> None:
        self.section_type = section_type
        self.heading = heading
        self.heading_line = heading_line
        self.lines: List[LogicalLine] = []


def _body_median_size(lines: Sequence[LogicalLine]) -> Optional[float]:
    weighted: List[float] = []
    for line in lines:
        size = line.max_font_size_pt or line.font_size_pt
        if size:
            weighted.extend([float(size)] * min(len(line.text), 50))
    if not weighted:
        return None
    weighted.sort()
    return weighted[len(weighted) // 2]


def _section_heading_type(
    line: LogicalLine, body_size: Optional[float]
) -> Optional[str]:
    """Return the section type if ``line`` starts a new section, else None.

    A known keyword heading needs short line length plus light evidence
    (not a bullet line, unless it is a real DOCX heading style).  Unknown
    headings only break sections when they look like section titles:
    Heading 1 / Title style, mostly-caps, or clearly larger than body text.
    Bold-only short lines are entry subheadings (job/project titles), not
    section breaks - that distinction is what keeps experience entries
    inside the experience section.
    """
    text = line.text.strip()
    if not text:
        return None
    words = text.split()
    short = len(words) <= 8 and len(text) <= 80
    larger = bool(
        body_size
        and line.max_font_size_pt
        and line.max_font_size_pt >= 1.3 * body_size
    )
    classified = classify_section_heading(text)
    if classified is not None:
        if line.is_heading_style:
            return classified
        if line.is_bullet:
            return None
        if short:
            return classified
        if (line.is_bold or larger or _is_mostly_caps(text)) and len(words) <= 12:
            return classified
        return None
    if line.is_bullet:
        return None
    if line.is_in_table and not line.is_heading_style:
        # A DOCX table data cell is not an (unknown) section heading on
        # caps/size evidence alone: mostly-caps cells such as a "PMP" or
        # "SQL" certification/skills entry used to split the table into a
        # spurious ``other`` section (losing the row).  Recognised keyword
        # headings and real Heading styles inside tables still break
        # sections above/below, preserving table-based resume layouts.
        return None
    if line.is_heading_style or _is_mostly_caps(text) or larger:
        if short or line.is_heading_style:
            return "other"
    return None


def _assemble_sections(lines: Sequence[LogicalLine]) -> List[_SectionBuilder]:
    body_size = _body_median_size(lines)
    builders: List[_SectionBuilder] = [
        _SectionBuilder("personal_info", heading=None)
    ]
    for line in lines:
        section_type = _section_heading_type(line, body_size)
        if section_type is None:
            builders[-1].lines.append(line)
            continue
        if (
            section_type == "other"
            and len(builders) == 1
            and builders[0].heading is None
            and builders[0].heading_line is None
        ):
            # Opening name/title block: a large or Title-styled name line is
            # personal-info content, not an unknown section heading.  This
            # exemption lasts only until the first real section heading.
            builders[-1].lines.append(line)
            continue
        current = builders[-1]
        # Merge a "Contact"-style heading into the implicit opening
        # personal-info block instead of creating a second one.
        if (
            section_type == "personal_info"
            and current.section_type == "personal_info"
            and current.heading is None
            and current.heading_line is None
        ):
            current.heading = line.text.strip()
            current.heading_line = line
            continue
        builders.append(
            _SectionBuilder(section_type, heading=line.text.strip(), heading_line=line)
        )
    # Drop a leading implicit block that never received content or a heading.
    return [
        b for b in builders
        if b.lines or b.heading_line is not None
    ]


# ---------------------------------------------------------------------------
# Entry segmentation + structured builders (per section type)
# ---------------------------------------------------------------------------
def _segment_entries(lines: Sequence[LogicalLine]) -> List[List[LogicalLine]]:
    """Split a section's lines into entries at subheading-like lines.

    A non-bullet line flagged ``is_subheading_hint`` starts a new entry when
    the current entry already has content.  With no such signals the whole
    section is one entry (single-role / single-project resumes).
    """
    entries: List[List[LogicalLine]] = []
    current: List[LogicalLine] = []
    for line in lines:
        if (
            current
            and not line.is_bullet
            and line.is_subheading_hint
            and any(not existing.is_bullet for existing in current)
        ):
            entries.append(current)
            current = [line]
        else:
            current.append(line)
    if current:
        entries.append(current)
    return entries


def _detect_header_count(entry: Sequence[LogicalLine], max_header: int = 2) -> int:
    """How many leading non-bullet lines are the entry header (title/company)."""
    if entry and entry[0].is_bullet:
        return 0
    count = 0
    for line in entry:
        if count >= max_header:
            break
        if line.is_bullet:
            break
        if count == 0 or line.is_subheading_hint or _DATE_RANGE_RE.search(line.text) \
                or "|" in line.text or "—" in line.text or "–" in line.text:
            count += 1
        else:
            break
    return max(count, 1) if entry else 0


def _entry_body_lines(
    entry: Sequence[LogicalLine], header_count: int
) -> Tuple[List[str], List[str]]:
    """Split post-header lines into (bullets_in_order, prose_lines).

    A non-bullet line directly following bullet content is treated as a
    wrapped continuation of the last bullet (physical PDF lines wrap).
    Prose before any bullet is returned separately.
    """
    bullets: List[str] = []
    prose: List[str] = []
    seen_bullet = False
    for line in list(entry)[header_count:]:
        if line.is_bullet:
            bullets.append(line.text.strip())
            seen_bullet = True
        elif seen_bullet and bullets:
            bullets[-1] = f"{bullets[-1]} {line.text.strip()}".strip()
        else:
            prose.append(line.text.strip())
    return bullets, prose


def _header_dates(entry: Sequence[LogicalLine], header_count: int) -> Optional[str]:
    for line in list(entry)[: max(header_count, 1)]:
        dates = _extract_dates(line.text)
        if dates:
            return dates
    return None


def _split_header_parts(text: str) -> List[str]:
    parts = re.split(r"\s*(?:\||•|·)\s*|\s+[-–—]{1,2}\s+", text)
    return [part.strip(" ,") for part in parts if part.strip(" ,")]


def _looks_like_title(text: str) -> bool:
    lowered = text.lower()
    return any(keyword in lowered for keyword in _TITLE_KEYWORDS)


def _parse_company_location(
    text: str,
) -> Tuple[Optional[str], Optional[str]]:
    """Split ``Company, City ST`` style text into (company, location)."""
    text = _strip_dates(text).strip(" ,")
    if not text or _is_date_only_token(text):
        return None, None
    if "," in text:
        head, _, tail = text.rpartition(",")
        tail = tail.strip()
        if tail and len(tail.split()) <= 4 and not _looks_like_title(tail):
            return head.strip(" ,") or None, tail or None
    return text, None


def _build_experience_entry(entry: Sequence[LogicalLine]) -> Dict[str, Any]:
    header_count = _detect_header_count(entry, max_header=2)
    header_lines = [line.text.strip() for line in entry[:header_count] if not line.is_bullet]
    dates = _header_dates(entry, header_count)
    job_title: Optional[str] = None
    company: Optional[str] = None
    location: Optional[str] = None

    # Strip date ranges from the WHOLE header line before splitting it:
    # splitting first let the "-" inside "Jan 2022 - Present" create a
    # spurious "Present" part that then became the company/location.
    cleaned_first = _strip_dates(header_lines[0]) if header_lines else ""
    parts = [
        part
        for part in _split_header_parts(cleaned_first)
        if part and not _is_date_only_token(part)
    ]
    if len(parts) >= 3:
        job_title = parts[0] or None
        company = parts[1] or None
        location = parts[2] or None
    elif len(parts) == 2:
        # "Title | Company" vs "Company | Title": a title keyword decides;
        # otherwise assume the common Title | Company order.
        if _looks_like_title(parts[1]) and not _looks_like_title(parts[0]):
            job_title, company = parts[1], parts[0]
        else:
            job_title, company = parts[0], parts[1]
    elif len(parts) == 1:
        # "Software Engineer at ExampleCorp": the dates are already gone,
        # so a title-like left side before the last " at " splits cleanly.
        at_matches = list(re.finditer(r"\s+at\s+", parts[0]))
        at_match = at_matches[-1] if at_matches else None
        left = parts[0][: at_match.start()].strip(" ,") if at_match else ""
        right = parts[0][at_match.end():].strip(" ,") if at_match else ""
        if (
            at_match
            and left
            and _looks_like_title(left)
            and right
            and len(right.split()) <= 5
            and not _is_date_only_token(right)
        ):
            job_title, company = left or None, right or None
        else:
            job_title = parts[0] or None
    if len(header_lines) > 1:
        # Same whole-line date strip as the first header line, for the
        # same reason: a date range on line 2 must not split into parts.
        cleaned_second = _strip_dates(header_lines[1])
        extra_parts = [
            part
            for part in _split_header_parts(cleaned_second)
            if part and not _is_date_only_token(part)
        ]
        if company is None and extra_parts:
            company = extra_parts[0] or None
            if len(extra_parts) > 1 and location is None:
                location = extra_parts[1] or None
        elif company is not None and extra_parts and location is None:
            # Second header line like "City, ST" under "Title | Company".
            if len(" ".join(extra_parts).split()) <= 5:
                location = " ".join(extra_parts)
    if company and "," in company and location is None:
        company, location = _parse_company_location(company)

    bullets, prose = _entry_body_lines(entry, header_count)
    ordered_bullets = prose + bullets if prose and bullets else (prose or bullets)
    # Prose lines before bullets are description lines of the role; the
    # experience schema has no description field, so they stand as bullets
    # in original order (prose-then-bullets is also document order here).
    return {
        "job_title": job_title,
        "company": company,
        "dates": dates,
        "location": location,
        "bullets": [b for b in ordered_bullets if b],
    }


def _build_education_entry(entry: Sequence[LogicalLine]) -> Dict[str, Any]:
    lines = [line.text.strip() for line in entry]
    dates: Optional[str] = None
    for text in lines[:3]:
        dates = _extract_dates(text)
        if dates:
            break
    institution: Optional[str] = None
    degree: Optional[str] = None
    field: Optional[str] = None
    description_parts: List[str] = []

    non_bullet = [line.text.strip() for line in entry if not line.is_bullet]
    for index, text in enumerate(non_bullet):
        is_degree = _has_degree_keyword(text)
        cleaned = _strip_dates(text)
        if is_degree and degree is None:
            comma_parts = [p.strip() for p in cleaned.split(",") if p.strip()]
            # An organisation-like comma part is the institution, wherever
            # it sits: "B.Tech in Computer Science, Example University"
            # and "Example University, B.Tech in Computer Science" both
            # previously swapped institution/field.  The remaining parts
            # are the degree phrase.
            inst_index = next(
                (
                    i for i, part in enumerate(comma_parts)
                    if len(comma_parts) >= 2 and _looks_like_institution(part)
                ),
                None,
            )
            if inst_index is not None:
                if institution is None:
                    institution = comma_parts[inst_index]
                remaining = [
                    part for i, part in enumerate(comma_parts) if i != inst_index
                ]
                if len(remaining) >= 2:
                    degree = remaining[0] or None
                    if field is None and len(remaining[-1].split()) <= 6:
                        field = remaining[-1] or None
                elif len(remaining) == 1:
                    degree, parsed_field = _parse_degree_field(remaining[0])
                    if field is None:
                        field = parsed_field
            elif len(comma_parts) >= 2 and len(comma_parts[-1].split()) <= 6:
                # No institution keyword: keep the previous behaviour
                # ("Degree, Field" with the institution on another line).
                degree = comma_parts[0] or None
                if field is None:
                    field = comma_parts[-1] or None
            else:
                degree, parsed_field = _parse_degree_field(cleaned)
                if field is None:
                    field = parsed_field
        elif (
            institution is None
            and not is_degree
            and cleaned
            and _extract_dates(text) != text
        ):
            # First non-degree, non-date-only line: "University Name" or
            # "University Name, City".
            comma_parts = [p.strip() for p in cleaned.split(",") if p.strip()]
            inst_index = next(
                (
                    i for i, part in enumerate(comma_parts)
                    if len(comma_parts) >= 2 and _looks_like_institution(part)
                ),
                None,
            )
            if inst_index is not None:
                institution = comma_parts[inst_index] or None
                # "Field, Institution": the part before the institution is
                # the field.  "Institution, City": the tail is a place,
                # not a field, so it is not assigned to ``field``.
                if inst_index == len(comma_parts) - 1 and inst_index > 0 and field is None:
                    candidate = ", ".join(comma_parts[:inst_index]).strip()
                    if candidate and len(candidate.split()) <= 6:
                        field = candidate or None
            elif re.sub(r"[\s\-–—,|•·]", "", text):
                institution = _parse_company_location(cleaned)[0] if "," in cleaned else cleaned
                if "," in cleaned:
                    # Keep the institution name before the city when the
                    # tail looks like a place; otherwise keep full text.
                    head, _, tail = cleaned.rpartition(",")
                    if len(tail.strip().split()) <= 4:
                        institution = head.strip()
                _ = index  # (index retained for debugging clarity)
        elif cleaned:
            description_parts.append(cleaned)
    for line in entry:
        if line.is_bullet:
            description_parts.append(line.text.strip())
    description = " ".join(part for part in description_parts if part).strip() or None
    return {
        "institution": institution or None,
        "degree": degree or None,
        "field": field or None,
        "dates": dates,
        "description": description,
    }


def _build_project_entry(entry: Sequence[LogicalLine]) -> Dict[str, Any]:
    header_count = _detect_header_count(entry, max_header=2)
    bullets, prose = _entry_body_lines(entry, header_count)
    technologies: List[str] = []
    links: List[str] = []

    name: Optional[str] = None
    if entry:
        name = entry[0].text.strip()
        bracket = re.search(r"\[([^\]]+)\]", name)
        if bracket:
            technologies.extend(_split_items(bracket.group(1)))
            name = (name[: bracket.start()] + name[bracket.end():]).strip(" ,-–—")
    # "Technologies: X, Y" / "Tech Stack: ..." lines anywhere in the header.
    kept_prose: List[str] = []
    for text in prose:
        tech_match = re.match(
            r"(?i)(?:technologies|tech(?:nology)?\s*stack|tools(?: used)?|"
            r"skills used|built with)\s*:\s*(.+)$",
            text,
        )
        if tech_match:
            technologies.extend(_split_items(tech_match.group(1)))
        else:
            kept_prose.append(text)
    description_text = " ".join(kept_prose).strip()
    for line in entry:
        links.extend(_extract_links(line.text))
    if description_text:
        for url in links:
            description_text = description_text.replace(url, "").strip()
        description_text = re.sub(r"\s+", " ", description_text).strip(" ,|")
    # De-duplicate technologies case-insensitively, order preserved.
    seen: set = set()
    unique_tech: List[str] = []
    for tech in technologies:
        key = tech.lower()
        if key not in seen:
            seen.add(key)
            unique_tech.append(tech)
    return {
        "name": name or None,
        "description": description_text or None,
        "technologies": unique_tech,
        "links": links,
        "bullets": [b for b in bullets if b],
    }


def _segment_list_entries(lines: Sequence[LogicalLine]) -> List[str]:
    """One text per entry for flat/list sections (certs, awards, papers).

    Bullet lines and subheading hints start entries; continuation lines are
    appended.  With neither signal, each line is its own entry.
    """
    has_bullets = any(line.is_bullet for line in lines)
    has_subheadings = any(
        line.is_subheading_hint and not line.is_bullet for line in lines
    )
    if not has_bullets and not has_subheadings:
        return [line.text.strip() for line in lines if line.text.strip()]
    entries: List[str] = []
    current: List[str] = []
    for line in lines:
        starts = line.is_bullet or (
            line.is_subheading_hint and current and not line.is_bullet
        )
        if starts and current:
            entries.append(" ".join(current).strip())
            current = [line.text.strip()]
        else:
            current.append(line.text.strip())
    if current:
        entries.append(" ".join(current).strip())
    return [entry for entry in entries if entry]


def _build_certification(text: str) -> Dict[str, Any]:
    dates = _extract_dates(text)
    name = text.strip()
    issuer: Optional[str] = None
    # "Name - Issuer, 2023" / "Name — Issuer (2023)" / "Name by Issuer"
    split_match = re.search(r"\s+[-–—]\s+", name)
    if split_match:
        issuer_raw = name[split_match.end():].strip()
        name = name[: split_match.start()].strip()
        issuer = _strip_dates(issuer_raw).strip(" ,()") or None
    else:
        by_match = re.search(r"\s+by\s+", name)
        if by_match and len(name[: by_match.start()].split()) >= 2:
            issuer_raw = name[by_match.end():].strip()
            name = name[: by_match.start()].strip()
            issuer = _strip_dates(issuer_raw).strip(" ,()") or None
    name = _TRAILING_YEAR_RE.sub("", _strip_dates(name)).strip(" ,")
    return {"name": name, "issuer": issuer, "year_or_dates": dates}


# Header-row words for DOCX certification tables ("Certification | Issuer
# | Year").  A row whose cells mostly match these is a header, not a cert.
_CERT_TABLE_HEADER_WORDS = frozenset({
    "certification", "certifications", "certificate", "certificates",
    "name", "title", "credential", "credentials", "course", "courses",
    "issuer", "issued by", "organization", "organisation", "provider",
    "authority", "year", "date", "dates", "year or dates", "completion year",
})


def _is_date_like_cell(text: str) -> bool:
    """True when a whole cell is just a year / month-year / date range."""
    cleaned = (text or "").strip().strip("()").strip()
    if not cleaned:
        return False
    return bool(
        _DATE_RANGE_RE.fullmatch(cleaned)
        or _MONTH_YEAR_RE.fullmatch(cleaned)
        or _YEAR_RE.fullmatch(cleaned)
    )


def _is_cert_table_header_row(cells: Sequence[str]) -> bool:
    if len(cells) < 2:
        return False
    hits = 0
    for cell in cells:
        normalized = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", cell.lower())).strip()
        if normalized in _CERT_TABLE_HEADER_WORDS:
            hits += 1
    return hits >= 2


def _certification_from_table_cells(
    cells: Sequence[str],
) -> Optional[Dict[str, Any]]:
    """One certification entry from one DOCX table row's cells.

    Name is the first non-date-like cell, ``year_or_dates`` comes from a
    year/date-like cell (else the first cell containing a date), and the
    issuer is the remaining cells joined (the schema has no separate
    description field).  Returns None for header rows and nameless rows -
    the previous per-cell segmentation emitted separate name/year entries
    (year entries even had ``name == ""``).
    """
    ordered: List[str] = []
    for cell in cells:
        text = (cell or "").strip()
        if not text:
            continue
        # Merged cells repeat across grid positions; drop consecutive dupes.
        if ordered and ordered[-1].lower() == text.lower():
            continue
        ordered.append(text)
    if not ordered or _is_cert_table_header_row(ordered):
        return None
    if len(ordered) == 1:
        cert = _build_certification(ordered[0])
        return cert if cert.get("name") else None

    name_index = next(
        (i for i, cell in enumerate(ordered) if not _is_date_like_cell(cell)),
        0,
    )
    year_index: Optional[int] = None
    year_or_dates: Optional[str] = None
    for i, cell in enumerate(ordered):
        if i != name_index and _is_date_like_cell(cell):
            year_index, year_or_dates = i, _extract_dates(cell)
            break
    if year_or_dates is None:
        for i, cell in enumerate(ordered):
            if i == name_index:
                continue
            dates = _extract_dates(cell)
            if dates:
                year_index, year_or_dates = i, dates
                break

    issuer_parts: List[str] = []
    for i, cell in enumerate(ordered):
        if i == name_index:
            continue
        if i == year_index and _is_date_like_cell(cell):
            continue
        cleaned = _strip_dates(cell).strip(" ,()")
        if cleaned and cleaned.lower() not in (p.lower() for p in issuer_parts):
            issuer_parts.append(cleaned)

    name_raw = ordered[name_index]
    name = _TRAILING_YEAR_RE.sub("", _strip_dates(name_raw)).strip(" ,")
    if not name:
        return None
    if not issuer_parts and re.search(r"\s+[-–—]\s+", name_raw):
        # Single logical cert packed into the name cell ("Name - Issuer").
        base = _build_certification(name_raw)
        if base.get("name"):
            return {
                "name": base["name"],
                "issuer": base.get("issuer"),
                "year_or_dates": year_or_dates or base.get("year_or_dates"),
            }
    return {
        "name": name,
        "issuer": " ".join(issuer_parts) or None,
        "year_or_dates": year_or_dates,
    }


# Exact normalised headings that start a spoken-language context.  Such a
# heading has no canonical section type, so section assembly absorbs it
# (and its table/list) into the preceding section; inside a certifications
# section its content must therefore be excluded explicitly, or a
# "Languages | Proficiency, English | Fluent" table becomes a spurious
# certification.  Exact matches only: "Language Certifications" as a cert
# category subheading is not affected, and bullet lines never match.
_LANGUAGES_HEADING_NORM = frozenset({
    "language", "languages", "language proficiency",
    "languages proficiency", "languages spoken", "spoken languages",
})


def _is_languages_heading_line(line: LogicalLine) -> bool:
    return (
        not line.is_bullet
        and _normalize_heading(line.text) in _LANGUAGES_HEADING_NORM
    )


def _build_certification_entries(
    lines: Sequence[LogicalLine],
) -> List[Dict[str, Any]]:
    """Certification entries for a certifications section, table-aware.

    Non-table lines keep the existing list segmentation.  DOCX table
    lines are grouped by (part, table, row) into ONE entry per row
    (cells in column order), so a "Name | Issuer | 2023" table yields one
    entry per certification instead of one entry per cell.  This runs
    only for the certifications section: tables under a skills heading
    land in the skills section and never reach here, and content under a
    bare Languages heading absorbed into this section is excluded (see
    ``_is_languages_heading_line``), so neither can emit certifications.
    """
    units: List[Tuple[str, Any]] = []
    text_parts: List[str] = []
    table_key: Optional[Tuple[Any, ...]] = None
    cells_by_column: Dict[int, List[str]] = {}

    def flush_text() -> None:
        if text_parts:
            units.append(("text", " ".join(text_parts)))
            text_parts.clear()

    def flush_table() -> None:
        nonlocal table_key, cells_by_column
        if table_key is not None:
            cells = [
                " ".join(cells_by_column[col]).strip()
                for col in sorted(cells_by_column)
                if " ".join(cells_by_column[col]).strip()
            ]
            if cells:
                units.append(("table", cells))
            table_key = None
            cells_by_column = {}

    for line in lines:
        text = line.text.strip()
        if not text:
            continue
        if not line.is_in_table and _is_languages_heading_line(line):
            # A Languages heading inside this section starts a new
            # (non-certification) context: stop emitting certifications
            # for the rest of the section.  Its text/table remains in the
            # section's raw sections[].text/layout, just not as certs.
            break
        if line.is_in_table:
            flush_text()
            key = (
                line.docx_part,
                line.docx_section_index,
                line.docx_table_index,
                int(line.docx_table_row or 0),
            )
            if key != table_key:
                flush_table()
                table_key = key
            cells_by_column.setdefault(int(line.docx_table_column or 0), []).append(text)
        else:
            flush_table()
            starts = line.is_bullet or (line.is_subheading_hint and bool(text_parts))
            if starts:
                flush_text()
            text_parts.append(text)
    flush_text()
    flush_table()

    entries: List[Dict[str, Any]] = []
    for kind, payload in units:
        if kind == "text":
            cert = _build_certification(payload)
            if cert.get("name"):
                entries.append(cert)
        else:
            cert = _certification_from_table_cells(payload)
            if cert is not None:
                entries.append(cert)
    return entries


def _build_achievement(text: str) -> Dict[str, Any]:
    match = re.match(r"^(?P<title>[^:–—-]{2,80}?)(?:\s*[:–—]\s+|\s+-\s+)(?P<rest>.+)$", text)
    if match and len(match.group("title").split()) <= 8:
        return {
            "title": match.group("title").strip(" ,"),
            "description": match.group("rest").strip() or None,
        }
    return {"title": text.strip(), "description": None}


def _build_publication(text: str) -> Dict[str, Any]:
    dates = _extract_dates(text)
    title = text.strip()
    venue: Optional[str] = None
    split_match = re.search(r"\s+[-–—]\s+", title)
    if split_match:
        venue_raw = title[split_match.end():].strip()
        title = title[: split_match.start()].strip()
        venue = _strip_dates(venue_raw).strip(" ,()") or None
    title = _TRAILING_YEAR_RE.sub("", _strip_dates(title)).strip(" ,")
    return {"title": title, "venue": venue, "year_or_dates": dates}


def _build_skills(lines: Sequence[LogicalLine]) -> List[Dict[str, Any]]:
    """Group skill lines into [{category, items}] per ARCH 9.4.

    ``Category: a, b`` lines become categorised entries; bare comma lists
    and one-per-line lists accumulate into uncategorised entries.
    """
    groups: List[Dict[str, Any]] = []
    uncategorized: Dict[str, Any] = {"category": None, "items": []}

    def flush_uncategorized() -> None:
        if uncategorized["items"]:
            groups.append(
                {"category": None, "items": list(uncategorized["items"])}
            )
            uncategorized["items"] = []

    def add_items(target: List[str], items: List[str]) -> None:
        seen = {item.lower() for item in target}
        for item in items:
            if item and item.lower() not in seen:
                target.append(item)
                seen.add(item.lower())

    for line in lines:
        text = line.text.strip()
        if not text:
            continue
        category_match = re.match(r"^(?P<cat>[A-Za-z][A-Za-z &/+]{1,40}?)\s*:\s*(?P<rest>.+)$", text)
        if category_match and len(category_match.group("cat").split()) <= 5:
            flush_uncategorized()
            items = _split_items(category_match.group("rest"))
            entry = {"category": category_match.group("cat").strip(), "items": []}
            add_items(entry["items"], items)
            groups.append(entry)
        elif "," in text or ";" in text or "|" in text:
            add_items(uncategorized["items"], _split_items(text))
        else:
            add_items(uncategorized["items"], [text])
    flush_uncategorized()
    return groups


def _build_personal_info(
    personal_builders: Sequence[_SectionBuilder],
    all_lines: Sequence[LogicalLine],
) -> Dict[str, Any]:
    personal_lines: List[LogicalLine] = []
    for builder in personal_builders:
        personal_lines.extend(builder.lines)
    # Email/links are specific enough to search document-wide; phone and
    # location/name stay scoped to personal/header-footer lines.
    searchable_all = "\n".join(line.text for line in all_lines)
    personal_text_lines = [
        line for line in personal_lines
        if line.source_format != "docx" or line.docx_part == "body"
    ]
    header_footer_lines = [
        line for line in all_lines
        if line.source_format == "docx" and line.docx_part in ("header", "footer")
    ]
    contact_scope = personal_text_lines + [
        line for line in header_footer_lines if line not in personal_text_lines
    ]

    full_name: Optional[str] = None
    for line in contact_scope:
        segments = re.split(r"\s*(?:\||•|·|/)\s*", line.text)
        found: Optional[str] = None
        for segment in segments:
            candidate = segment.strip(" ,-–—")
            candidate = _EMAIL_RE.sub("", candidate)
            candidate = _PHONE_CANDIDATE_RE.sub("", candidate)
            candidate = _URL_RE.sub("", candidate).strip(" ,-–—")
            words = candidate.split()
            if not (2 <= len(words) <= 5) or len(candidate) > 40:
                continue
            if not all(
                all(ch.isalpha() or ch in ".'-" for ch in word) for word in words
            ):
                continue
            lowered = candidate.lower()
            if any(keyword in lowered for keyword in (
                "resume", "curriculum", "vitae", "engineer", "developer",
                "scientist", "skills", "experience", "education",
            )):
                continue
            found = candidate
            break
        if found:
            full_name = found
            break

    email_match = _EMAIL_RE.search(searchable_all)
    email = email_match.group(0) if email_match else None

    phone: Optional[str] = None
    for line in contact_scope:
        phone = _extract_phone(line.text)
        if phone:
            break

    location: Optional[str] = None
    for line in contact_scope:
        for segment in re.split(r"\s*(?:\||•|·)\s*", line.text):
            candidate = segment.strip()
            if full_name and candidate.lower() == full_name.lower():
                continue
            if _EMAIL_RE.search(candidate) or _URL_RE.search(candidate):
                candidate = _EMAIL_RE.sub("", candidate)
                candidate = _URL_RE.sub("", candidate).strip(" ,|")
            if _looks_like_title(candidate) and "," not in candidate:
                continue
            zip_match = re.match(r"^(?P<place>[A-Za-z .'\-]+?,\s*[A-Za-z .'\-]+?)(?:\s+\d{5}(?:-\d{4})?)?$", candidate)
            if zip_match and len(candidate.split()) <= 6:
                location = zip_match.group("place").strip(" ,")
                break
            if candidate.strip().lower() == "remote":
                location = "Remote"
                break
        if location:
            break

    return {
        "full_name": full_name,
        "email": email,
        "phone": phone,
        "location": location,
        "links": _extract_links(searchable_all),
    }


# ---------------------------------------------------------------------------
# Per-section layout assembly
# ---------------------------------------------------------------------------
def _pdf_section_layout(builder: _SectionBuilder) -> Dict[str, Any]:
    spans = []
    pages: List[int] = []
    bboxes: List[List[float]] = []
    fonts: set = set()
    sizes: set = set()
    heading_spans = []
    all_lines = ([builder.heading_line] if builder.heading_line else []) + list(builder.lines)
    if builder.heading_line is not None:
        heading_spans = [s.to_dict() for s in builder.heading_line.pdf_spans]
    # Primary locators (pages/bboxes/spans) cover content lines only; the
    # heading line's spans live in heading_spans (font inventory below is
    # filled from content lines, then extended with the heading's).
    for line in builder.lines:
        if line.pdf_page is not None and line.pdf_page not in pages:
            pages.append(line.pdf_page)
        if line.pdf_bbox is not None:
            bboxes.append([round(float(v), 2) for v in line.pdf_bbox])
        for span in line.pdf_spans:
            spans.append(span.to_dict())
            if span.font:
                fonts.add(span.font)
            sizes.add(round(float(span.size), 2))
    for span_dict in heading_spans:
        if span_dict.get("font"):
            fonts.add(str(span_dict["font"]))
        if span_dict.get("size") is not None:
            sizes.add(round(float(span_dict["size"]), 2))
    extraction_source = "pymupdf"
    for line in all_lines:
        if line.extraction_source != "pymupdf":
            extraction_source = line.extraction_source
            break
    return {
        "source_format": "pdf",
        "extraction_source": extraction_source,
        "pages": pages,
        "bboxes": bboxes,
        "spans": spans,
        "heading_spans": heading_spans,
        "fonts": sorted(fonts),
        "font_sizes": sorted(sizes),
    }


def _docx_section_layout(
    builder: _SectionBuilder,
    layout: DocumentLayout,
) -> Dict[str, Any]:
    paragraph_indices: List[int] = []
    table_cells: Dict[Tuple[int, int, int], List[int]] = {}
    header_refs: List[Dict[str, Any]] = []
    footer_refs: List[Dict[str, Any]] = []
    run_styles: List[Dict[str, Any]] = []
    paragraph_styles: Dict[str, Optional[str]] = {}

    # Run-style lookup for body paragraphs from the captured document layout.
    body_runs = {
        p.paragraph_index: p for p in layout.docx_paragraphs
    }
    cell_runs: Dict[Tuple[int, int, int, int], ParagraphLayout] = {}
    for table in layout.docx_tables:
        for cell in table.cells:
            for para in cell.paragraphs:
                cell_runs[(cell.table_index, cell.row, cell.column, para.paragraph_index)] = para

    # Content locators only (heading paragraph is in
    # heading_paragraph_indices; its run style is appended separately below).
    for line in builder.lines:
        if line.docx_table_index is not None:
            key = (
                int(line.docx_table_index),
                int(line.docx_table_row or 0),
                int(line.docx_table_column or 0),
            )
            cell_indices = table_cells.setdefault(key, [])
            if line.docx_cell_paragraph_index is not None and \
                    line.docx_cell_paragraph_index not in cell_indices:
                cell_indices.append(int(line.docx_cell_paragraph_index))
            para = cell_runs.get(
                (key[0], key[1], key[2], int(line.docx_cell_paragraph_index or 0))
            )
            if para is not None:
                run_styles.append({
                    "paragraph_index": para.paragraph_index,
                    "part": line.docx_part,
                    "table": {"table_index": key[0], "row": key[1], "column": key[2]},
                    "style_name": para.style_name,
                    "runs": [run.to_dict() for run in para.runs],
                })
                paragraph_styles[
                    f"table{key[0]}:row{key[1]}:col{key[2]}:p{para.paragraph_index}"
                ] = para.style_name
            continue
        if line.docx_part == "header":
            header_refs.append({
                "section_index": line.docx_section_index,
                "paragraph_index": line.docx_paragraph_index,
            })
            continue
        if line.docx_part == "footer":
            footer_refs.append({
                "section_index": line.docx_section_index,
                "paragraph_index": line.docx_paragraph_index,
            })
            continue
        if line.docx_paragraph_index is not None:
            idx = int(line.docx_paragraph_index)
            if idx not in paragraph_indices:
                paragraph_indices.append(idx)
            para = body_runs.get(idx)
            if para is not None:
                run_styles.append({
                    "paragraph_index": para.paragraph_index,
                    "part": "body",
                    "table": None,
                    "style_name": para.style_name,
                    "runs": [run.to_dict() for run in para.runs],
                })
                paragraph_styles[f"body:{idx}"] = para.style_name

    # Heading run style (content lists above exclude the heading paragraph).
    heading_line = builder.heading_line
    if heading_line is not None and heading_line.docx_part == "body":
        if heading_line.docx_table_index is not None:
            h_key = (
                int(heading_line.docx_table_index),
                int(heading_line.docx_table_row or 0),
                int(heading_line.docx_table_column or 0),
                int(heading_line.docx_cell_paragraph_index or 0),
            )
            h_para = cell_runs.get(h_key)
            if h_para is not None:
                run_styles.append({
                    "paragraph_index": h_para.paragraph_index,
                    "part": "body",
                    "table": {"table_index": h_key[0], "row": h_key[1], "column": h_key[2]},
                    "style_name": h_para.style_name,
                    "runs": [run.to_dict() for run in h_para.runs],
                })
                paragraph_styles[
                    f"table{h_key[0]}:row{h_key[1]}:col{h_key[2]}:p{h_para.paragraph_index}"
                ] = h_para.style_name
        elif heading_line.docx_paragraph_index is not None:
            h_para = body_runs.get(int(heading_line.docx_paragraph_index))
            if h_para is not None:
                run_styles.append({
                    "paragraph_index": h_para.paragraph_index,
                    "part": "body",
                    "table": None,
                    "style_name": h_para.style_name,
                    "runs": [run.to_dict() for run in h_para.runs],
                })
                paragraph_styles[f"body:{h_para.paragraph_index}"] = h_para.style_name

    return {
        "source_format": "docx",
        "paragraph_indices": paragraph_indices,
        "heading_paragraph_indices": [
            int(builder.heading_line.docx_paragraph_index)
        ] if (
            builder.heading_line is not None
            and builder.heading_line.docx_table_index is None
            and builder.heading_line.docx_part == "body"
            and builder.heading_line.docx_paragraph_index is not None
        ) else [],
        "table_cells": [
            {
                "table_index": table_index,
                "row": row,
                "column": column,
                "cell_paragraph_indices": indices,
            }
            for (table_index, row, column), indices in sorted(table_cells.items())
        ],
        "header_refs": header_refs,
        "footer_refs": footer_refs,
        "run_styles": run_styles,
        "paragraph_styles": paragraph_styles,
    }


def _build_parsed_resume(
    lines: List[LogicalLine],
    source_format: str,
    layout: DocumentLayout,
    warnings: List[Dict[str, str]],
) -> Dict[str, Any]:
    if not any(line.text.strip() for line in lines):
        raise EmptyResumeError(
            "No resume text could be extracted from this document."
        )
    builders = _assemble_sections(lines)

    summary: Optional[str] = None
    skills: List[Dict[str, Any]] = []
    education: List[Dict[str, Any]] = []
    experience: List[Dict[str, Any]] = []
    internships: List[Dict[str, Any]] = []
    projects: List[Dict[str, Any]] = []
    certifications: List[Dict[str, Any]] = []
    achievements: List[Dict[str, Any]] = []
    publications: List[Dict[str, Any]] = []

    for builder in builders:
        texts = [line.text.strip() for line in builder.lines if line.text.strip()]
        if builder.section_type == "summary":
            joined = re.sub(r"\s+", " ", " ".join(texts)).strip()
            if joined:
                summary = f"{summary} {joined}".strip() if summary else joined
        elif builder.section_type == "skills":
            skills.extend(_build_skills(builder.lines))
        elif builder.section_type == "education":
            education.extend(
                _build_education_entry(entry)
                for entry in _segment_entries(builder.lines)
            )
        elif builder.section_type == "experience":
            experience.extend(
                _build_experience_entry(entry)
                for entry in _segment_entries(builder.lines)
            )
        elif builder.section_type == "internship":
            internships.extend(
                _build_experience_entry(entry)
                for entry in _segment_entries(builder.lines)
            )
        elif builder.section_type == "projects":
            projects.extend(
                _build_project_entry(entry)
                for entry in _segment_entries(builder.lines)
            )
        elif builder.section_type == "certifications":
            # Section context governs table interpretation: only lines in a
            # certifications section become certification entries, and DOCX
            # table rows are grouped into one entry per row (see
            # _build_certification_entries).  Tables under a skills heading
            # live in the skills section and emit no certs; content under
            # an absorbed Languages heading is excluded there too.
            certifications.extend(_build_certification_entries(builder.lines))
        elif builder.section_type == "achievements":
            achievements.extend(
                _build_achievement(text)
                for text in _segment_list_entries(builder.lines)
            )
        elif builder.section_type == "publications":
            publications.extend(
                _build_publication(text)
                for text in _segment_list_entries(builder.lines)
            )

    personal_builders = [b for b in builders if b.section_type == "personal_info"]
    personal_info = _build_personal_info(personal_builders, lines)

    counters: Counter = Counter()
    sections: List[Dict[str, Any]] = []
    plain_blocks: List[str] = []
    for builder in builders:
        counters[builder.section_type] += 1
        section_id = f"{builder.section_type}-{counters[builder.section_type]}"
        text = "\n".join(
            line.text.strip() for line in builder.lines if line.text.strip()
        )
        section_layout = (
            _pdf_section_layout(builder)
            if source_format == "pdf"
            else _docx_section_layout(builder, layout)
        )
        sections.append({
            "section_id": section_id,
            "section_type": builder.section_type,
            "heading": builder.heading,
            "text": text,
            "layout": section_layout,
        })
        block_parts = [builder.heading, text] if builder.heading else [text]
        block = "\n".join(part for part in block_parts if part).strip()
        if block:
            plain_blocks.append(block)

    return {
        "source_format": source_format,
        "is_reconstructed": source_format == "pdf",
        "personal_info": personal_info,
        "summary": summary,
        "skills": skills,
        "education": education,
        "experience": experience,
        "internships": internships,
        "projects": projects,
        "certifications": certifications,
        "achievements": achievements,
        "publications": publications,
        "sections": sections,
        "layout": layout.to_dict(),
        "plain_text": "\n\n".join(plain_blocks),
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# File-level helpers
# ---------------------------------------------------------------------------
def _ensure_resume_file(path: PathLike) -> Path:
    resume_path = Path(path)
    if not resume_path.is_file():
        raise CorruptDocumentError(
            "The resume file could not be found.",
            details={"path": str(resume_path)},
        )
    if resume_path.stat().st_size == 0:
        raise CorruptDocumentError(
            "The uploaded file is empty (0 bytes) and is not a readable "
            "resume document."
        )
    return resume_path


def _check_magic(path: Path, kind: str) -> None:
    with path.open("rb") as handle:
        head = handle.read(1024)
    if kind == "pdf" and b"%PDF-" not in head:
        raise CorruptDocumentError(
            "This file is not a valid PDF (missing PDF header). It may be "
            "corrupt or a different format renamed to .pdf."
        )
    if kind == "docx" and not head.startswith(b"PK\x03\x04"):
        raise CorruptDocumentError(
            "This file is not a valid DOCX (missing ZIP package header). It "
            "may be corrupt or a different format renamed to .docx."
        )


def _check_pdf_trailer(path: Path) -> None:
    """Reject a truncated PDF that PyMuPDF would otherwise silently repair.

    PyMuPDF rebuilds a missing xref/trailer and recovers partial text from
    a cut-off file, so without this check a truncated upload parsed as a
    plausible-looking partial resume.  A well-formed PDF ends with the
    ``%%EOF`` marker (possibly plus trailing whitespace/newlines), so its
    absence from the file tail means the file was truncated/damaged.
    """
    size = path.stat().st_size
    tail_len = min(size, 4096)
    with path.open("rb") as handle:
        handle.seek(size - tail_len)
        tail = handle.read(tail_len)
    if b"%%EOF" not in tail:
        raise CorruptDocumentError(
            "This PDF appears truncated or damaged (its end-of-file marker "
            "is missing), so it cannot be read reliably. Please re-export "
            "or re-upload the complete file.",
            details={"reason": "missing %%EOF trailer (truncated PDF)"},
        )


# ---------------------------------------------------------------------------
# PDF entry point
# ---------------------------------------------------------------------------
def parse_resume_pdf(path: PathLike) -> Dict[str, Any]:
    """Parse a PDF resume via PyMuPDF span geometry (+ pdfplumber fallback).

    Raises ``UnsupportedResumeFormatError`` (wrong extension),
    ``CorruptDocumentError`` (including truncated PDFs: missing ``%%EOF``
    trailer or implausibly little extractable text - accepted behaviour
    is documented in the module docstring), ``EncryptedPdfError``,
    ``ScannedPdfUnsupportedError`` (image-only/no text),
    ``EmptyResumeError`` (zero pages), or ``MissingDependencyError``.
    """
    resume_path = _ensure_resume_file(path)
    if resume_path.suffix.lower() != ".pdf":
        raise UnsupportedResumeFormatError(
            "Only .pdf resumes can be parsed by the PDF parser.",
            details={"extension": resume_path.suffix.lower() or None},
        )
    _check_magic(resume_path, "pdf")
    _check_pdf_trailer(resume_path)

    pages, layout = extract_pdf_pages(resume_path)
    if layout.page_count == 0:
        raise EmptyResumeError("This PDF has no pages.")
    warnings: List[Dict[str, str]] = []
    lines = pdf_lines_to_logical_lines(pages)

    if not any(line.text.strip() for line in lines):
        # Cross-check before declaring scanned: pdfplumber may rescue text
        # that PyMuPDF missed.  A missing pdfplumber must not mask the
        # scanned verdict, so its MissingDependencyError is swallowed here.
        fallback: List[LogicalLine] = []
        try:
            fallback = pdfplumber_logical_lines(resume_path)
        except MissingDependencyError:
            fallback = []
        if any(line.text.strip() for line in fallback):
            lines = fallback
            warnings.append({
                "code": "PDF_EXTRACTION_FALLBACK",
                "message": (
                    "Primary PDF text extraction found no text, so a "
                    "secondary extractor (pdfplumber) was used. Layout "
                    "fidelity (fonts/styles) is reduced for this resume."
                ),
            })
        else:
            image_total = sum(page.image_count for page in pages)
            # Same error code either way; only the explanation is honest
            # about whether images were actually found.  A blank/textless
            # PDF with zero images is not necessarily image-based.
            if image_total > 0:
                message = (
                    "This PDF contains no extractable text. It appears to be a "
                    "scanned or image-only document, which is not supported "
                    "(OCR is not available). Please upload a text-based PDF or "
                    "a DOCX resume."
                )
            else:
                message = (
                    "This PDF contains no extractable text and no embedded "
                    "images were found. It may be blank, or its text may not "
                    "be extractable, which is not supported (OCR is not "
                    "available). Please upload a text-based PDF or a DOCX "
                    "resume."
                )
            raise ScannedPdfUnsupportedError(
                message,
                details={
                    "page_count": layout.page_count,
                    "image_count": image_total,
                },
            )

    # Minimum-content sanity (the zero-text case already raised above as
    # scanned/empty): a structurally intact PDF that yields only a handful
    # of characters almost certainly lost content streams to damage, and
    # returning e.g. a name-only "resume" would be a silent partial parse.
    # 20 chars is far below any genuine resume (name + email alone exceed
    # it) and below every test fixture; it only rejects stub fragments.
    extracted_chars = sum(len(line.text.strip()) for line in lines)
    if extracted_chars < 20:
        raise CorruptDocumentError(
            "This PDF could not be fully read: only a few characters of "
            "text could be extracted, so the file appears truncated or "
            "damaged. Please re-export or re-upload the complete file.",
            details={
                "reason": "implausibly little extractable text",
                "extracted_chars": extracted_chars,
            },
        )

    if layout.columns_detected > 1:
        warnings.append({
            "code": "RECONSTRUCTION_APPROXIMATE",
            "message": (
                "A two-column layout was detected. Reconstruction of this "
                "PDF layout will be approximate; section order is preserved "
                "but pixel-identical fidelity is not guaranteed."
            ),
        })

    return _build_parsed_resume(lines, "pdf", layout, warnings)


# ---------------------------------------------------------------------------
# DOCX entry point
# ---------------------------------------------------------------------------
def _pt_or_none(value: Any) -> Optional[float]:
    if value is None:
        return None
    pt = getattr(value, "pt", None)
    if pt is not None:
        return float(pt)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _layout_from_paragraph(paragraph: Any, paragraph_index: int) -> ParagraphLayout:
    style = getattr(paragraph, "style", None)
    style_name = getattr(style, "name", None) if style is not None else None
    alignment = getattr(paragraph, "alignment", None)
    alignment_name = None
    if alignment is not None:
        alignment_name = getattr(alignment, "name", None) or str(alignment)
    line_spacing = paragraph.paragraph_format.line_spacing
    if isinstance(line_spacing, bool) or line_spacing is None:
        line_spacing_value: Optional[float] = None
    elif isinstance(line_spacing, (int, float)):
        line_spacing_value = float(line_spacing)
    else:
        line_spacing_value = None
    rule = paragraph.paragraph_format.line_spacing_rule
    runs: List[RunLayout] = []
    for run in paragraph.runs:
        color_obj = None
        try:
            rgb = run.font.color.rgb if run.font.color is not None else None
            color_obj = str(rgb) if rgb is not None else None
        except Exception:
            color_obj = None
        runs.append(
            RunLayout(
                text=run.text,
                font_name=run.font.name,
                font_size_pt=_pt_or_none(run.font.size),
                bold=run.bold,
                italic=run.italic,
                underline=run.underline,
                color=color_obj,
            )
        )
    return ParagraphLayout(
        paragraph_index=paragraph_index,
        text=paragraph.text,
        style_name=str(style_name) if style_name is not None else None,
        alignment=alignment_name,
        space_before_pt=_pt_or_none(paragraph.paragraph_format.space_before),
        space_after_pt=_pt_or_none(paragraph.paragraph_format.space_after),
        line_spacing=line_spacing_value,
        line_spacing_rule=str(rule) if rule is not None else None,
        runs=runs,
    )


def _effective_run_values(
    paragraph_layout: ParagraphLayout, style_font: Any
) -> Tuple[Optional[str], Optional[float], bool]:
    """Dominant (char-weighted) font name/size + bold-majority for a paragraph,
    falling back to the paragraph style's font where runs inherit."""
    style_name = getattr(style_font, "name", None) if style_font is not None else None
    style_size = _pt_or_none(getattr(style_font, "size", None)) if style_font is not None else None
    name_weights: Counter = Counter()
    size_weights: Counter = Counter()
    bold_chars = 0
    total_chars = 0
    for run in paragraph_layout.runs:
        weight = max(len(run.text), 0)
        if weight == 0:
            continue
        total_chars += weight
        font_name = run.font_name or style_name
        if font_name:
            name_weights[str(font_name)] += weight
        font_size = run.font_size_pt if run.font_size_pt is not None else style_size
        if font_size is not None:
            size_weights[float(font_size)] += weight
        if run.bold:
            bold_chars += weight
    dominant_name = name_weights.most_common(1)[0][0] if name_weights else None
    dominant_size = size_weights.most_common(1)[0][0] if size_weights else None
    is_bold = total_chars > 0 and (bold_chars / total_chars) >= 0.8
    return dominant_name, dominant_size, is_bold


def _line_from_docx_paragraph(
    paragraph_layout: ParagraphLayout,
    style_font: Any,
    *,
    docx_part: str = "body",
    docx_section_index: Optional[int] = None,
    table_ref: Optional[Dict[str, int]] = None,
) -> Optional[LogicalLine]:
    raw = paragraph_layout.text.strip()
    if not raw:
        return None
    clean, is_bullet, prefix = strip_bullet_prefix(raw)
    if not clean:
        return None
    font_name, font_size, is_bold = _effective_run_values(paragraph_layout, style_font)
    style_name = paragraph_layout.style_name or ""
    style_lower = style_name.lower()
    is_heading_style = style_lower in ("title", "heading 1") or style_lower.startswith("heading 1")
    is_subheading_hint = bool(
        is_bold
        or style_lower.startswith("heading")
        or style_lower == "title"
    )
    line = LogicalLine(
        text=clean,
        raw_text=raw,
        source_format="docx",
        extraction_source="python-docx",
        is_bullet=is_bullet,
        bullet_prefix=prefix,
        is_subheading_hint=is_subheading_hint,
        is_heading_style=is_heading_style,
        style_name=paragraph_layout.style_name,
        font_name=font_name,
        font_size_pt=font_size,
        max_font_size_pt=font_size,
        is_bold=is_bold,
        docx_part=docx_part,
        docx_section_index=docx_section_index,
    )
    if table_ref is not None:
        line.docx_table_index = table_ref["table_index"]
        line.docx_table_row = table_ref["row"]
        line.docx_table_column = table_ref["column"]
        line.docx_cell_paragraph_index = paragraph_layout.paragraph_index
        line.docx_paragraph_index = paragraph_layout.paragraph_index
    else:
        line.docx_paragraph_index = paragraph_layout.paragraph_index
    return line


def _paragraph_has_numbering(paragraph: Any) -> bool:
    # Real Word numbering (w:numPr in pPr) has no glyph in paragraph.text;
    # honour it so list items without a typed bullet still count as bullets.
    # (Glyph bullets are stripped from the text itself by strip_bullet_prefix.)
    try:
        p_pr = paragraph._p.find(
            "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}pPr"
        )
        if p_pr is None:
            return False
        return p_pr.find(
            "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}numPr"
        ) is not None
    except Exception:
        return False


def _scan_for_text_boxes(path: Path) -> bool:
    """True if any word-processor XML part contains text-box content."""
    try:
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                if name.startswith("word/") and name.endswith(".xml"):
                    xml_text = archive.read(name).decode("utf-8", errors="ignore")
                    if "txbxContent" in xml_text:
                        return True
    except (zipfile.BadZipFile, KeyError, OSError):
        return False
    return False


def parse_resume_docx(path: PathLike) -> Dict[str, Any]:
    """Parse a DOCX resume via python-docx, recording indices + run styles.

    Body paragraphs and tables are interleaved in true document order
    (walked via the body element tree), headers/footers (first occurrence
    per part; linked duplicates skipped) wrap the body, and every line
    keeps its paragraph/table-cell index + run styles for Task 07 editing.
    Original files are only read, never modified.
    """
    resume_path = _ensure_resume_file(path)
    if resume_path.suffix.lower() != ".docx":
        raise UnsupportedResumeFormatError(
            "Only .docx resumes can be parsed by the DOCX parser.",
            details={"extension": resume_path.suffix.lower() or None},
        )
    _check_magic(resume_path, "docx")

    try:
        import docx
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError as exc:
        raise MissingDependencyError(
            "python-docx is required to parse DOCX resumes but is not "
            "installed. Install it (see requirements.txt: python-docx) and "
            "retry.",
            details={"package": "python-docx"},
        ) from exc

    try:
        document = docx.Document(str(resume_path))
    except Exception as exc:
        raise CorruptDocumentError(
            "This DOCX file could not be opened. It may be corrupt or not a "
            "real .docx document.",
            details={"reason": str(exc)},
        ) from exc

    warnings: List[Dict[str, str]] = []
    has_text_boxes = _scan_for_text_boxes(resume_path)
    if has_text_boxes:
        warnings.append({
            "code": "TEXT_BOX_CONTENT_NOT_EDITABLE",
            "message": (
                "This resume contains text inside text boxes/shapes, which "
                "cannot be extracted or edited and will not appear in the "
                "parsed content. They are preserved in the original file "
                "but should be considered view-only."
            ),
        })

    # --- Capture layouts -------------------------------------------------
    body_paragraph_layouts: Dict[int, ParagraphLayout] = {}
    for index, paragraph in enumerate(document.paragraphs):
        body_paragraph_layouts[index] = _layout_from_paragraph(paragraph, index)

    table_layouts: List[TableLayout] = []
    for table_index, table in enumerate(document.tables):
        cells: List[TableCellLayout] = []
        for row_index, row in enumerate(table.rows):
            for col_index, cell in enumerate(row.cells):
                # Vertically merged cells repeat the same cell object; keep
                # every grid position (Task 07 needs grid coordinates).
                cell_paragraphs = [
                    _layout_from_paragraph(paragraph, p_index)
                    for p_index, paragraph in enumerate(cell.paragraphs)
                ]
                cells.append(
                    TableCellLayout(
                        table_index=table_index,
                        row=row_index,
                        column=col_index,
                        paragraphs=cell_paragraphs,
                    )
                )
        style_name = None
        try:
            style_name = table.style.name if table.style is not None else None
        except Exception:
            style_name = None
        table_layouts.append(
            TableLayout(
                table_index=table_index,
                style_name=str(style_name) if style_name else None,
                row_count=len(table.rows),
                column_count=len(table.columns) if table.columns else 0,
                cells=cells,
            )
        )

    section_setups: List[SectionPageSetup] = []
    for section_index, section in enumerate(document.sections):
        orientation = getattr(section, "orientation", None)
        section_setups.append(
            SectionPageSetup(
                section_index=section_index,
                page_width_pt=_pt_or_none(section.page_width),
                page_height_pt=_pt_or_none(section.page_height),
                top_margin_pt=_pt_or_none(section.top_margin),
                bottom_margin_pt=_pt_or_none(section.bottom_margin),
                left_margin_pt=_pt_or_none(section.left_margin),
                right_margin_pt=_pt_or_none(section.right_margin),
                header_distance_pt=_pt_or_none(section.header_distance),
                footer_distance_pt=_pt_or_none(section.footer_distance),
                orientation=(
                    getattr(orientation, "name", None) or str(orientation)
                ) if orientation is not None else None,
            )
        )

    def first_section_margins() -> Optional[Dict[str, Optional[float]]]:
        if not section_setups:
            return None
        first = section_setups[0]
        return {
            "top": first.top_margin_pt,
            "bottom": first.bottom_margin_pt,
            "left": first.left_margin_pt,
            "right": first.right_margin_pt,
        }

    def style_font_of(paragraph: Any) -> Any:
        try:
            return paragraph.style.font if paragraph.style is not None else None
        except Exception:
            return None

    # --- Build logical lines: headers, body (in document order), footers -
    lines: List[LogicalLine] = []
    headers_extra: List[Dict[str, Any]] = []
    footers_extra: List[Dict[str, Any]] = []

    def add_part_lines(
        part: Any, part_name: str, section_index: int, extra_sink: List[Dict[str, Any]]
    ) -> None:
        captured: List[ParagraphLayout] = []
        for p_index, paragraph in enumerate(part.paragraphs):
            layout_para = _layout_from_paragraph(paragraph, p_index)
            captured.append(layout_para)
            line = _line_from_docx_paragraph(
                layout_para,
                style_font_of(paragraph),
                docx_part=part_name,
                docx_section_index=section_index,
            )
            # Real Word numbering (w:numPr) with no glyph in the text.
            if line is not None and not line.is_bullet and _paragraph_has_numbering(paragraph):
                line.is_bullet = True
            if line is not None:
                lines.append(line)
        for t_index, table in enumerate(getattr(part, "tables", []) or []):
            for row_index, row in enumerate(table.rows):
                for col_index, cell in enumerate(row.cells):
                    for p_index, paragraph in enumerate(cell.paragraphs):
                        if not paragraph.text.strip():
                            continue
                        layout_para = _layout_from_paragraph(paragraph, p_index)
                        line = _line_from_docx_paragraph(
                            layout_para,
                            style_font_of(paragraph),
                            docx_part=part_name,
                            docx_section_index=section_index,
                            table_ref={
                                "table_index": t_index,
                                "row": row_index,
                                "column": col_index,
                            },
                        )
                        if line is not None:
                            lines.append(line)
        extra_sink.append({
            "section_index": section_index,
            "paragraphs": [para.to_dict() for para in captured],
        })

    header_lines_start = len(lines)
    for section_index, section in enumerate(document.sections):
        try:
            header = section.header
            linked = bool(getattr(header, "is_linked_to_previous", False))
        except Exception:
            continue
        if section_index > 0 and linked:
            continue  # same header as previous section; avoid duplication
        add_part_lines(header, "header", section_index, headers_extra)
    _ = header_lines_start

    # Body in true document order via the body element tree, mapping child
    # elements back to the Paragraph/Table objects captured above.
    paragraph_by_element = {
        id(paragraph._p): (index, paragraph)
        for index, paragraph in enumerate(document.paragraphs)
    }
    table_by_element = {
        id(table._tbl): (index, table)
        for index, table in enumerate(document.tables)
    }
    seen_paragraphs: set = set()
    seen_tables: set = set()
    try:
        body_children = list(document.element.body.iterchildren())
    except Exception:
        body_children = []
    for child in body_children:
        tag = child.tag.rsplit("}", 1)[-1] if "}" in child.tag else child.tag
        if tag == "p" and id(child) in paragraph_by_element:
            index, paragraph = paragraph_by_element[id(child)]
            seen_paragraphs.add(index)
            line = _line_from_docx_paragraph(
                body_paragraph_layouts[index], style_font_of(paragraph)
            )
            if line is not None and not line.is_bullet and _paragraph_has_numbering(paragraph):
                line.is_bullet = True
            if line is not None:
                lines.append(line)
        elif tag == "tbl" and id(child) in table_by_element:
            table_index, _table = table_by_element[id(child)]
            seen_tables.add(table_index)
            table_layout = table_layouts[table_index]
            for cell in table_layout.cells:
                for para_layout in cell.paragraphs:
                    if not para_layout.text.strip():
                        continue
                    # Style font lookup for cells: ParagraphLayout style has
                    # no font object handy; run-level values suffice.
                    line = _line_from_docx_paragraph(
                        para_layout,
                        None,
                        table_ref={
                            "table_index": cell.table_index,
                            "row": cell.row,
                            "column": cell.column,
                        },
                    )
                    if line is not None:
                        lines.append(line)
    # Safety net: anything the tree walk missed (exotic structures) appends
    # in index order rather than being lost.
    for index in sorted(set(body_paragraph_layouts) - seen_paragraphs):
        line = _line_from_docx_paragraph(
            body_paragraph_layouts[index],
            style_font_of(document.paragraphs[index]),
        )
        if line is not None:
            lines.append(line)
    for table_index in sorted(set(range(len(table_layouts))) - seen_tables):
        for cell in table_layouts[table_index].cells:
            for para_layout in cell.paragraphs:
                if not para_layout.text.strip():
                    continue
                line = _line_from_docx_paragraph(
                    para_layout,
                    None,
                    table_ref={
                        "table_index": cell.table_index,
                        "row": cell.row,
                        "column": cell.column,
                    },
                )
                if line is not None:
                    lines.append(line)

    for section_index, section in enumerate(document.sections):
        try:
            footer = section.footer
            linked = bool(getattr(footer, "is_linked_to_previous", False))
        except Exception:
            continue
        if section_index > 0 and linked:
            continue
        add_part_lines(footer, "footer", section_index, footers_extra)

    fonts: set = set()
    for para in body_paragraph_layouts.values():
        for run in para.runs:
            if run.font_name:
                fonts.add(run.font_name)
    for table in table_layouts:
        for cell in table.cells:
            for para in cell.paragraphs:
                for run in para.runs:
                    if run.font_name:
                        fonts.add(run.font_name)

    layout = DocumentLayout(
        source_format="docx",
        page_count=None,  # DOCX pagination requires rendering (Task 08)
        page_width_pt=section_setups[0].page_width_pt if section_setups else None,
        page_height_pt=section_setups[0].page_height_pt if section_setups else None,
        margins_pt=first_section_margins(),
        fonts=sorted(fonts),
        columns_detected=1,
        has_text_boxes=has_text_boxes,
        docx_paragraphs=[body_paragraph_layouts[i] for i in sorted(body_paragraph_layouts)],
        docx_tables=table_layouts,
        docx_sections=section_setups,
        docx_extra={"headers": headers_extra, "footers": footers_extra},
    )
    return _build_parsed_resume(lines, "docx", layout, warnings)


# ---------------------------------------------------------------------------
# Dispatcher
# ---------------------------------------------------------------------------
def parse_resume(path: PathLike) -> Dict[str, Any]:
    """Parse a resume PDF or DOCX by extension.

    Dispatch is by (case-insensitive) suffix; each format parser also
    verifies its magic bytes, so a renamed non-PDF ``.pdf`` fails as
    corrupt rather than producing garbage.  Unsupported extensions raise
    :class:`UnsupportedResumeFormatError`.
    """
    resume_path = Path(path)
    suffix = resume_path.suffix.lower()
    if suffix == ".pdf":
        return parse_resume_pdf(resume_path)
    if suffix == ".docx":
        return parse_resume_docx(resume_path)
    raise UnsupportedResumeFormatError(
        "Unsupported resume format. Please upload a PDF (.pdf) or Word "
        "(.docx) resume.",
        details={"extension": suffix or None},
    )
