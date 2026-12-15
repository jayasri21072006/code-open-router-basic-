"""Style/geometry capture structures shared by the resume parser and editors.

This module is the lowest layer of the document engine: standard-library
only, no sibling imports, so ``pdf_editor`` and ``resume_parser`` can both
depend on it without cycles.  It defines:

* the typed parse errors (all ``ValueError`` subclasses).  The canonical
  definitions live here because extraction code in ``pdf_editor`` must raise
  them too; ``backend.services.resume_parser`` re-exports them so integration
  code can import every error from one place.
* serialisable dataclasses for PDF span geometry, DOCX run/paragraph/table
  styles, page setup, and the unified ``LogicalLine`` the section classifier
  consumes.
* ``strip_bullet_prefix`` - shared bullet-glyph handling.

``DocumentLayout.to_dict()`` output is JSON-serialisable (tuples become
lists, sizes are floats in points).  Page numbers are **1-based** everywhere
in PDF structures.  DOCX paragraph indices are indices into the relevant
``python-docx`` collection (``document.paragraphs`` for body text, the
within-cell list for table cells, the header/footer part list for
headers/footers) - the exact namespace is recorded per logical line.

Task 07 (editing/reconstruction) replays these structures; Task 03 only
captures them.  Nothing here edits a document.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

__all__ = [
    "ResumeParseError",
    "UnsupportedResumeFormatError",
    "CorruptDocumentError",
    "EncryptedPdfError",
    "EmptyResumeError",
    "ScannedPdfUnsupportedError",
    "MissingDependencyError",
    "BBox",
    "PdfSpan",
    "PdfLine",
    "PdfPageLayout",
    "RunLayout",
    "ParagraphLayout",
    "TableCellLayout",
    "TableLayout",
    "SectionPageSetup",
    "DocumentLayout",
    "LogicalLine",
    "strip_bullet_prefix",
]


# ---------------------------------------------------------------------------
# Typed errors (canonical definitions; re-exported by resume_parser)
#
# ``code`` values mirror ARCHITECTURE.md section 9.7 where a locked code
# exists, so integration (backend-developer's utils/errors.py) can map them
# mechanically.  ENCRYPTED_PDF and DEPENDENCY_MISSING have no locked HTTP
# code yet: suggested mapping is 422 CORRUPT_DOCUMENT and 500
# DOCUMENT_GENERATION_FAILED/INTERNAL_ERROR respectively - integration owns
# that final mapping.
# ---------------------------------------------------------------------------
class ResumeParseError(ValueError):
    """Base class for all resume-parsing failures.  A ``ValueError``."""

    code = "RESUME_PARSE_ERROR"

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.message = message
        self.details: Dict[str, Any] = dict(details or {})


class UnsupportedResumeFormatError(ResumeParseError):
    code = "UNSUPPORTED_MEDIA_TYPE"


class CorruptDocumentError(ResumeParseError):
    code = "CORRUPT_DOCUMENT"


class EncryptedPdfError(ResumeParseError):
    code = "ENCRYPTED_PDF"


class EmptyResumeError(ResumeParseError):
    code = "EMPTY_RESUME"


class ScannedPdfUnsupportedError(ResumeParseError):
    """PDF has pages/images but no extractable text (OCR is out of scope v1)."""

    code = "SCANNED_PDF_UNSUPPORTED"


class MissingDependencyError(ResumeParseError):
    """An optional runtime dependency (PyMuPDF/python-docx/pdfplumber) is absent."""

    code = "DEPENDENCY_MISSING"


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------
BBox = Tuple[float, float, float, float]  # (x0, y0, x1, y1), points, top-left origin

_BULLET_RE = re.compile(
    r"^\s*(?P<prefix>[•·▪▸►◦●○✓✔*+\-–—])\s+(?P<text>.+)$"
)
_NUMBERED_RE = re.compile(r"^\s*(?P<prefix>\d{1,2}[.)])\s+(?P<text>.+)$")


def strip_bullet_prefix(text: str) -> Tuple[str, bool, Optional[str]]:
    """Strip a leading bullet glyph or short numbering like ``1.``/``2)``.

    Returns ``(clean_text, is_bullet, prefix_or_None)``.  A leading hyphen is
    only treated as a bullet when followed by whitespace, so negative
    numbers / ranges at line start are not mangled.
    """
    match = _BULLET_RE.match(text) or _NUMBERED_RE.match(text)
    if not match:
        return text.strip(), False, None
    return match.group("text").strip(), True, match.group("prefix")


def _bbox_list(bbox: Optional[BBox]) -> Optional[List[float]]:
    return [round(float(v), 2) for v in bbox] if bbox is not None else None


# ---------------------------------------------------------------------------
# PDF geometry (PyMuPDF span dicts -> these structures)
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class PdfSpan:
    """One text span from ``page.get_text("dict")``.  ``page`` is 1-based."""

    page: int
    text: str
    font: str
    size: float
    flags: int
    color: int
    bbox: BBox
    origin: Optional[Tuple[float, float]] = None
    block_no: int = 0
    line_no: int = 0

    @property
    def is_bold(self) -> bool:
        return bool(self.flags & 16)  # PyMuPDF span flags bit 4 (16) = bold

    @property
    def is_italic(self) -> bool:
        return bool(self.flags & 2)  # PyMuPDF span flags bit 1 (2) = italic

    def to_dict(self) -> Dict[str, Any]:
        return {
            "page": self.page,
            "text": self.text,
            "font": self.font,
            "size": round(float(self.size), 2),
            "flags": self.flags,
            "color": self.color,
            "bbox": _bbox_list(self.bbox),
            "origin": [round(float(v), 2) for v in self.origin]
            if self.origin is not None
            else None,
            "block_no": self.block_no,
            "line_no": self.line_no,
        }


@dataclass
class PdfLine:
    """Spans that PyMuPDF grouped into one visual line on one page."""

    page: int
    bbox: BBox
    spans: List[PdfSpan] = field(default_factory=list)
    block_no: int = 0
    line_no: int = 0

    @property
    def text(self) -> str:
        parts: List[str] = []
        previous: Optional[PdfSpan] = None
        for span in self.spans:
            if previous is not None and parts:
                gap = span.bbox[0] - previous.bbox[2]
                if (
                    gap > 0.25 * max(float(span.size), float(previous.size), 1.0)
                    and not parts[-1].endswith((" ", "\t"))
                    and not span.text.startswith((" ", "\t"))
                ):
                    parts.append(" ")
            parts.append(span.text)
            previous = span
        return "".join(parts)

    @property
    def width(self) -> float:
        return float(self.bbox[2] - self.bbox[0])

    def to_dict(self) -> Dict[str, Any]:
        return {
            "page": self.page,
            "bbox": _bbox_list(self.bbox),
            "block_no": self.block_no,
            "line_no": self.line_no,
            "text": self.text,
            "spans": [span.to_dict() for span in self.spans],
        }


@dataclass
class PdfPageLayout:
    page: int  # 1-based
    width_pt: float
    height_pt: float
    rotation: int = 0
    image_count: int = 0
    lines: List[PdfLine] = field(default_factory=list)  # reading order

    def to_dict(self) -> Dict[str, Any]:
        return {
            "page": self.page,
            "width_pt": round(float(self.width_pt), 2),
            "height_pt": round(float(self.height_pt), 2),
            "rotation": self.rotation,
            "image_count": self.image_count,
            "lines": [line.to_dict() for line in self.lines],
        }


# ---------------------------------------------------------------------------
# DOCX style capture (python-docx runs/paragraphs/tables/sections)
# ---------------------------------------------------------------------------
@dataclass
class RunLayout:
    text: str
    font_name: Optional[str] = None
    font_size_pt: Optional[float] = None
    bold: Optional[bool] = None
    italic: Optional[bool] = None
    underline: Optional[bool] = None
    color: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text,
            "font_name": self.font_name,
            "font_size_pt": self.font_size_pt,
            "bold": self.bold,
            "italic": self.italic,
            "underline": self.underline,
            "color": self.color,
        }


@dataclass
class ParagraphLayout:
    """One paragraph.  ``paragraph_index`` is the index within its own
    collection (body ``document.paragraphs``, a cell's ``.paragraphs``, or a
    header/footer part's ``.paragraphs``); the owning collection is recorded
    by the containing structure / logical line."""

    paragraph_index: int
    text: str
    style_name: Optional[str] = None
    alignment: Optional[str] = None
    space_before_pt: Optional[float] = None
    space_after_pt: Optional[float] = None
    line_spacing: Optional[float] = None
    line_spacing_rule: Optional[str] = None
    runs: List[RunLayout] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "paragraph_index": self.paragraph_index,
            "text": self.text,
            "style_name": self.style_name,
            "alignment": self.alignment,
            "space_before_pt": self.space_before_pt,
            "space_after_pt": self.space_after_pt,
            "line_spacing": self.line_spacing,
            "line_spacing_rule": self.line_spacing_rule,
            "runs": [run.to_dict() for run in self.runs],
        }


@dataclass
class TableCellLayout:
    table_index: int
    row: int
    column: int
    # paragraph_index values inside ``paragraphs`` are indices within this
    # cell's own paragraph list (cell.paragraphs), in order.
    paragraphs: List[ParagraphLayout] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(p.text for p in self.paragraphs if p.text.strip())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "table_index": self.table_index,
            "row": self.row,
            "column": self.column,
            "paragraph_indices": [p.paragraph_index for p in self.paragraphs],
            "text": self.text,
            "paragraphs": [p.to_dict() for p in self.paragraphs],
        }


@dataclass
class TableLayout:
    table_index: int
    style_name: Optional[str] = None
    row_count: int = 0
    column_count: int = 0
    cells: List[TableCellLayout] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "table_index": self.table_index,
            "style_name": self.style_name,
            "row_count": self.row_count,
            "column_count": self.column_count,
            "cells": [cell.to_dict() for cell in self.cells],
        }


@dataclass
class SectionPageSetup:
    section_index: int
    page_width_pt: Optional[float] = None
    page_height_pt: Optional[float] = None
    top_margin_pt: Optional[float] = None
    bottom_margin_pt: Optional[float] = None
    left_margin_pt: Optional[float] = None
    right_margin_pt: Optional[float] = None
    header_distance_pt: Optional[float] = None
    footer_distance_pt: Optional[float] = None
    orientation: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "section_index": self.section_index,
            "page_width_pt": self.page_width_pt,
            "page_height_pt": self.page_height_pt,
            "top_margin_pt": self.top_margin_pt,
            "bottom_margin_pt": self.bottom_margin_pt,
            "left_margin_pt": self.left_margin_pt,
            "right_margin_pt": self.right_margin_pt,
            "header_distance_pt": self.header_distance_pt,
            "footer_distance_pt": self.footer_distance_pt,
            "orientation": self.orientation,
        }


@dataclass
class DocumentLayout:
    """Document-level geometry/style capture for one parsed resume."""

    source_format: str  # "pdf" | "docx"
    page_count: Optional[int] = None  # DOCX: None (pagination needs rendering)
    page_width_pt: Optional[float] = None
    page_height_pt: Optional[float] = None
    margins_pt: Optional[Dict[str, Optional[float]]] = None
    fonts: List[str] = field(default_factory=list)
    columns_detected: int = 1
    has_text_boxes: bool = False
    pdf_pages: List[PdfPageLayout] = field(default_factory=list)
    docx_paragraphs: List[ParagraphLayout] = field(default_factory=list)
    docx_tables: List[TableLayout] = field(default_factory=list)
    docx_sections: List[SectionPageSetup] = field(default_factory=list)
    # Free-form DOCX extras (headers/footers per section) keyed for Task 07.
    docx_extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        base: Dict[str, Any] = {
            "source_format": self.source_format,
            "page_count": self.page_count,
            "page_width_pt": self.page_width_pt,
            "page_height_pt": self.page_height_pt,
            "margins_pt": self.margins_pt,
            "fonts": list(self.fonts),
            "columns_detected": self.columns_detected,
            "has_text_boxes": self.has_text_boxes,
        }
        if self.source_format == "pdf":
            base["pdf_pages"] = [page.to_dict() for page in self.pdf_pages]
        else:
            base["docx"] = {
                "paragraphs": [p.to_dict() for p in self.docx_paragraphs],
                "tables": [t.to_dict() for t in self.docx_tables],
                "sections": [s.to_dict() for s in self.docx_sections],
                "headers": self.docx_extra.get("headers", []),
                "footers": self.docx_extra.get("footers", []),
            }
        return base


# ---------------------------------------------------------------------------
# Unified logical line consumed by the section classifier / builders
# ---------------------------------------------------------------------------
@dataclass
class LogicalLine:
    """One line of resume text in reading order, from either source format.

    ``text`` is bullet-stripped; ``raw_text`` keeps the original.  Exactly one
    location family is populated: PDF fields, or DOCX fields (whose
    ``docx_paragraph_index`` namespace depends on ``docx_part`` / table
    fields - see inline comments).
    """

    text: str
    raw_text: str = ""
    source_format: str = "pdf"  # "pdf" | "docx"
    extraction_source: str = "pymupdf"  # "pymupdf" | "pdfplumber" | "python-docx"
    is_bullet: bool = False
    bullet_prefix: Optional[str] = None
    is_subheading_hint: bool = False
    is_heading_style: bool = False  # DOCX Heading 1 / Title style
    style_name: Optional[str] = None
    font_name: Optional[str] = None
    font_size_pt: Optional[float] = None  # dominant (char-weighted) size
    max_font_size_pt: Optional[float] = None
    is_bold: bool = False
    # PDF location
    pdf_page: Optional[int] = None  # 1-based
    pdf_bbox: Optional[BBox] = None
    pdf_spans: List[PdfSpan] = field(default_factory=list)
    # DOCX location
    docx_part: str = "body"  # "body" | "header" | "footer"
    docx_paragraph_index: Optional[int] = None  # index within its part list
    docx_section_index: Optional[int] = None  # header/footer owner section
    docx_table_index: Optional[int] = None
    docx_table_row: Optional[int] = None
    docx_table_column: Optional[int] = None
    docx_cell_paragraph_index: Optional[int] = None  # within-cell index

    def __post_init__(self) -> None:
        if not self.raw_text:
            self.raw_text = self.text

    @property
    def is_in_table(self) -> bool:
        return self.docx_table_index is not None

    def location_dict(self) -> Dict[str, Any]:
        """JSON-serialisable source location for per-section layout assembly."""
        if self.source_format == "pdf":
            return {
                "source_format": "pdf",
                "extraction_source": self.extraction_source,
                "page": self.pdf_page,
                "bbox": _bbox_list(self.pdf_bbox),
                "spans": [span.to_dict() for span in self.pdf_spans],
            }
        return {
            "source_format": "docx",
            "part": self.docx_part,
            "paragraph_index": self.docx_paragraph_index,
            "section_index": self.docx_section_index,
            "table_index": self.docx_table_index,
            "table_row": self.docx_table_row,
            "table_column": self.docx_table_column,
            "cell_paragraph_index": self.docx_cell_paragraph_index,
            "style_name": self.style_name,
        }
