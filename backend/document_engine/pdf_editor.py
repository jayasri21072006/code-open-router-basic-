"""PDF span extraction and reading-order utilities (Task 03 scope).

Primary extraction is PyMuPDF (``fitz`` / ``pymupdf``) ``get_text("dict")``
span data - font, size, flags, bbox per span - because that geometry is the
layout metadata Task 07 needs to reconstruct a faithful DOCX.  Flat
``extract_text()`` output is deliberately *not* used for parsing.

Reading order: lines are ordered by their physical layout.  A page with a
detected column gutter (see :func:`detect_column_gutter`) is read as
left-column then right-column within each band separated by full-width
lines (name headings, rules of text spanning the page).  Single-column
pages are simply top-to-bottom, left-to-right.

``pdfplumber`` is used only as a fallback cross-check when PyMuPDF finds no
text at all on a non-empty PDF (extraction-quirk rescue before declaring
the file scanned/image-only).  It is never the primary path.

Task 07 additions (same module, Task 03 APIs unchanged): faithful DOCX
reconstruction from captured spans (:func:`build_reconstructed_docx`, via a
pure :func:`_plan_reconstruction`) and guarded in-place text replacement
(:func:`replace_text_in_pdf` - redact + insert, only when the replacement
measurably fits its box).  Imports of ``fitz``/``pdfplumber``/``docx`` are
lazy so the module imports cleanly (and ``py_compile``/pure-logic tests run)
before dependencies are installed.
"""

from __future__ import annotations

import statistics
from collections import Counter
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple, Union

try:  # package import (uvicorn backend.main:app)
    from .layout_preserver import (
        BBox,
        CorruptDocumentError,
        DocumentLayout,
        EncryptedPdfError,
        LogicalLine,
        MissingDependencyError,
        PdfLine,
        PdfPageLayout,
        PdfSpan,
        strip_bullet_prefix,
    )
except ImportError:  # pragma: no cover - direct-module fallback
    from backend.document_engine.layout_preserver import (  # type: ignore
        BBox,
        CorruptDocumentError,
        DocumentLayout,
        EncryptedPdfError,
        LogicalLine,
        MissingDependencyError,
        PdfLine,
        PdfPageLayout,
        PdfSpan,
        strip_bullet_prefix,
    )

__all__ = [
    "open_pdf_document",
    "get_pdf_page_count",
    "extract_pdf_pages",
    "extract_pdf_text",
    "order_lines_reading_order",
    "detect_column_gutter",
    "pdf_lines_to_logical_lines",
    "pdfplumber_logical_lines",
    # Task 07: reconstruction + in-place replacement
    "PdfEditError",
    "build_reconstructed_docx",
    "replace_text_in_pdf",
]

PathLike = Union[str, Path]

# A line at least this wide (fraction of page width) is a full-width line:
# it breaks column bands instead of belonging to one column.
_FULL_WIDTH_FRACTION = 0.62
# Column gutter search window / minimum size (fractions of page width).
_GUTTER_MIN_FRACTION = 0.30
_GUTTER_MAX_FRACTION = 0.65
_GUTTER_MIN_GAP_FRACTION = 0.07


def _load_fitz() -> Any:
    """Import PyMuPDF under whichever module name the installed version uses."""
    try:
        import fitz  # older PyMuPDF (<1.24 exposes fitz)

        return fitz
    except ImportError:
        pass
    try:
        import pymupdf  # newer PyMuPDF (>=1.24 canonical name)

        return pymupdf
    except ImportError as exc:
        raise MissingDependencyError(
            "PyMuPDF is required to parse PDF resumes but is not installed. "
            "Install it (see requirements.txt: PyMuPDF) and retry.",
            details={"package": "PyMuPDF"},
        ) from exc


@contextmanager
def open_pdf_document(path: PathLike) -> Iterator[Any]:
    """Open a PDF read-only, mapping failures to typed parser errors.

    Raises :class:`EncryptedPdfError` for password-protected files and
    :class:`CorruptDocumentError` for anything PyMuPDF cannot open.  The
    caller must use this as a context manager; the document is closed.
    """
    fitz = _load_fitz()
    try:
        doc = fitz.open(str(path))
    except Exception as exc:  # fitz.FileDataError / RuntimeError across versions
        raise CorruptDocumentError(
            "This PDF could not be opened. It may be corrupt or not a real "
            "PDF file.",
            details={"reason": str(exc)},
        ) from exc
    try:
        needs_pass = bool(getattr(doc, "needs_pass", False))
        if bool(getattr(doc, "is_encrypted", False)) or needs_pass:
            # An empty-password authenticate succeeds only for PDFs that are
            # encrypted with an empty user password but otherwise readable;
            # treat every genuinely locked file as unsupported-for-parse.
            # (Judge by needs_pass afterwards, not authenticate()'s return,
            # whose meaning varies across PyMuPDF versions.)
            try:
                doc.authenticate("")
            except Exception:
                pass
            unlocked = not bool(getattr(doc, "needs_pass", False))
            if not unlocked:
                raise EncryptedPdfError(
                    "This PDF is password-protected/encrypted and cannot be "
                    "parsed. Please upload an unprotected copy."
                )
        yield doc
    finally:
        doc.close()


def get_pdf_page_count(path: PathLike) -> int:
    """Exact PDF page count via PyMuPDF (``len(doc)``)."""
    with open_pdf_document(path) as doc:
        return int(len(doc))


def _extract_raw_lines(page: Any, page_no: int) -> List[PdfLine]:
    """All text lines of one page in PyMuPDF block order (unsorted)."""
    data = page.get_text("dict")
    lines: List[PdfLine] = []
    for block_no, block in enumerate(data.get("blocks", [])):
        if block.get("type") != 0:  # 0 = text block; others are images etc.
            continue
        for line_no, raw_line in enumerate(block.get("lines", [])):
            spans: List[PdfSpan] = []
            for raw_span in raw_line.get("spans", []):
                text = raw_span.get("text", "")
                if not text.strip():
                    continue
                bbox = tuple(float(v) for v in raw_span.get("bbox", (0, 0, 0, 0)))
                origin_raw = raw_span.get("origin")
                origin = (
                    (float(origin_raw[0]), float(origin_raw[1]))
                    if origin_raw is not None
                    else None
                )
                spans.append(
                    PdfSpan(
                        page=page_no,
                        text=text,
                        font=str(raw_span.get("font", "")),
                        size=float(raw_span.get("size", 0.0)),
                        flags=int(raw_span.get("flags", 0)),
                        color=int(raw_span.get("color", 0)),
                        bbox=bbox,  # type: ignore[arg-type]
                        origin=origin,
                        block_no=block_no,
                        line_no=line_no,
                    )
                )
            if not spans:
                continue
            bbox = tuple(float(v) for v in raw_line.get("bbox", (0, 0, 0, 0)))
            lines.append(
                PdfLine(
                    page=page_no,
                    bbox=bbox,  # type: ignore[arg-type]
                    spans=spans,
                    block_no=block_no,
                    line_no=line_no,
                )
            )
    return lines


def detect_column_gutter(
    lines: List[PdfLine], page_width: float
) -> Optional[float]:
    """Detect a two-column gutter x-coordinate, or ``None`` for one column.

    Method: look at the distinct line-start x0 values.  A genuine column
    split shows up as a wide empty gap between left-column starts and
    right-column starts, inside the middle band of the page, with at least
    two lines starting on each side and *no* (non-full-width) line crossing
    the gap.  Single-column resumes fail this safely: body starts cluster at
    the left margin and bullet indents are far narrower than the minimum
    gap, while wrapped lines start at the margin again.
    """
    if page_width <= 0 or len(lines) < 4:
        return None
    non_full = [ln for ln in lines if ln.width < _FULL_WIDTH_FRACTION * page_width]
    if len(non_full) < 4:
        return None
    starts = sorted({round(float(ln.bbox[0])) for ln in non_full})
    best: Optional[Tuple[float, float]] = None  # (gap, gutter_x)
    for left_start, right_start in zip(starts, starts[1:]):
        gap = right_start - left_start
        if gap < _GUTTER_MIN_GAP_FRACTION * page_width:
            continue
        left_lines = [ln for ln in non_full if ln.bbox[0] <= left_start + 1]
        right_count = sum(1 for ln in non_full if ln.bbox[0] >= right_start - 1)
        if len(left_lines) < 2 or right_count < 2:
            continue
        # The gutter itself lies between the furthest extent of left-starting
        # lines and the right column's start - NOT at the midpoint of the
        # starts, which left-column text legitimately crosses.
        left_max_x1 = max(float(ln.bbox[2]) for ln in left_lines)
        if left_max_x1 >= right_start:
            continue
        gutter = (left_max_x1 + float(right_start)) / 2.0
        if not (
            _GUTTER_MIN_FRACTION * page_width
            <= gutter
            <= _GUTTER_MAX_FRACTION * page_width
        ):
            continue
        crosses = any(ln.bbox[0] < gutter < ln.bbox[2] for ln in non_full)
        if crosses:
            continue
        if best is None or gap > best[0]:
            best = (float(gap), float(gutter))
    return best[1] if best else None


def order_lines_reading_order(
    lines: List[PdfLine], page_width: float
) -> Tuple[List[PdfLine], int]:
    """Order one page's lines for reading; returns ``(lines, column_count)``.

    Full-width lines act as band separators: bands between them are emitted
    in top-to-bottom order, and inside a two-column band the whole left
    column precedes the right column (PDF generators often interleave
    columns row-by-row, which scrambles section order if read naively).
    """
    if not lines:
        return [], 1
    by_y = sorted(lines, key=lambda ln: (round(float(ln.bbox[1]) / 3.0), ln.bbox[0]))
    gutter = detect_column_gutter(lines, page_width)
    if gutter is None:
        return by_y, 1

    ordered: List[PdfLine] = []
    band: List[PdfLine] = []

    def flush_band() -> None:
        if not band:
            return
        left = sorted(
            [ln for ln in band if (ln.bbox[0] + ln.bbox[2]) / 2.0 < gutter],
            key=lambda ln: (ln.bbox[1], ln.bbox[0]),
        )
        right = sorted(
            [ln for ln in band if (ln.bbox[0] + ln.bbox[2]) / 2.0 >= gutter],
            key=lambda ln: (ln.bbox[1], ln.bbox[0]),
        )
        ordered.extend(left)
        ordered.extend(right)
        band.clear()

    for line in by_y:
        if line.width >= _FULL_WIDTH_FRACTION * page_width and band:
            flush_band()
            ordered.append(line)
        elif line.width >= _FULL_WIDTH_FRACTION * page_width and not band:
            ordered.append(line)
        else:
            band.append(line)
    flush_band()
    return ordered, 2


def extract_pdf_pages(path: PathLike) -> Tuple[List[PdfPageLayout], DocumentLayout]:
    """Extract every page's lines in reading order plus document geometry.

    Returns one :class:`PdfPageLayout` per page (lines already in reading
    order) and a :class:`DocumentLayout` summary (page count/size from the
    first page, unique fonts, detected columns = max over pages).  An empty
    (zero-page or textless) result is *returned*, not raised, so the parser
    can distinguish empty vs scanned PDFs after its pdfplumber cross-check.
    """
    pages: List[PdfPageLayout] = []
    fonts: set = set()
    columns = 1
    first_width: Optional[float] = None
    first_height: Optional[float] = None
    with open_pdf_document(path) as doc:
        for index in range(len(doc)):
            page = doc.load_page(index)
            page_no = index + 1  # 1-based externally
            width = float(page.rect.width)
            height = float(page.rect.height)
            if first_width is None:
                first_width, first_height = width, height
            try:
                image_count = len(page.get_images())
            except Exception:
                image_count = 0
            raw_lines = _extract_raw_lines(page, page_no)
            ordered, page_columns = order_lines_reading_order(raw_lines, width)
            columns = max(columns, page_columns)
            for line in ordered:
                for span in line.spans:
                    if span.font:
                        fonts.add(span.font)
            pages.append(
                PdfPageLayout(
                    page=page_no,
                    width_pt=width,
                    height_pt=height,
                    rotation=int(getattr(page, "rotation", 0) or 0),
                    image_count=image_count,
                    lines=ordered,
                )
            )
    layout = DocumentLayout(
        source_format="pdf",
        page_count=len(pages),
        page_width_pt=first_width,
        page_height_pt=first_height,
        margins_pt=None,  # not reliably derivable from span geometry; honest None
        fonts=sorted(fonts),
        columns_detected=columns,
        pdf_pages=pages,
    )
    return pages, layout


def extract_pdf_text(path: PathLike) -> str:
    """Plain text of a PDF in reading order (convenience for JD/plain-text reuse)."""
    pages, _layout = extract_pdf_pages(path)
    return "\n".join(
        line.text.strip() for page in pages for line in page.lines if line.text.strip()
    )


def _body_font_size(lines: List[PdfLine]) -> Optional[float]:
    """Char-weighted median span size: the de-facto body text size."""
    weighted: List[float] = []
    for line in lines:
        for span in line.spans:
            weighted.extend([float(span.size)] * min(len(span.text), 50))
    return float(statistics.median(weighted)) if weighted else None


def _dominant_span(spans: List[PdfSpan]) -> PdfSpan:
    return max(spans, key=lambda s: len(s.text))


def pdf_lines_to_logical_lines(pages: List[PdfPageLayout]) -> List[LogicalLine]:
    """Convert reading-ordered PDF pages to unified :class:`LogicalLine`s."""
    all_lines = [line for page in pages for line in page.lines]
    body_size = _body_font_size(all_lines)
    logical: List[LogicalLine] = []
    for line in all_lines:
        raw = line.text.strip()
        if not raw:
            continue
        clean, is_bullet, prefix = strip_bullet_prefix(raw)
        if not clean:
            continue
        dominant = _dominant_span(line.spans)
        total_chars = sum(len(s.text) for s in line.spans) or 1
        bold_chars = sum(len(s.text) for s in line.spans if s.is_bold)
        max_size = max(float(s.size) for s in line.spans)
        is_bold = (bold_chars / total_chars) >= 0.8
        subheading_hint = bool(
            is_bold
            or (body_size is not None and max_size >= 1.18 * body_size)
        )
        logical.append(
            LogicalLine(
                text=clean,
                raw_text=raw,
                source_format="pdf",
                extraction_source="pymupdf",
                is_bullet=is_bullet,
                bullet_prefix=prefix,
                is_subheading_hint=subheading_hint,
                font_name=dominant.font or None,
                font_size_pt=float(dominant.size),
                max_font_size_pt=max_size,
                is_bold=is_bold,
                pdf_page=line.page,
                pdf_bbox=tuple(float(v) for v in line.bbox),  # type: ignore[arg-type]
                pdf_spans=list(line.spans),
            )
        )
    return logical


def pdfplumber_logical_lines(path: PathLike) -> List[LogicalLine]:
    """Fallback line extraction via pdfplumber word geometry.

    Only used by the parser when PyMuPDF yields zero text, to rule out a
    PyMuPDF extraction quirk before declaring a PDF scanned/image-only.
    Font/style fidelity is lower here (words carry size/fontname only, no
    bold flags), which the returned lines record via
    ``extraction_source="pdfplumber"`` and empty span lists.
    Raises :class:`MissingDependencyError` if pdfplumber is not installed
    and :class:`CorruptDocumentError` if it cannot open the file either.
    """
    try:
        import pdfplumber
    except ImportError as exc:
        raise MissingDependencyError(
            "pdfplumber is required for the PDF cross-check but is not "
            "installed. Install it (see requirements.txt: pdfplumber).",
            details={"package": "pdfplumber"},
        ) from exc
    logical: List[LogicalLine] = []
    try:
        with pdfplumber.open(str(path)) as pdf:
            for page_index, page in enumerate(pdf.pages):
                try:
                    words = page.extract_words(
                        x_tolerance=2, y_tolerance=3, extra_attrs=["size", "fontname"]
                    )
                except TypeError:
                    # Older pdfplumber without extra_attrs support.
                    words = page.extract_words(x_tolerance=2, y_tolerance=3)
                # Group words into lines by near-equal top coordinate.
                groups: List[List[Dict[str, Any]]] = []
                for word in sorted(words, key=lambda w: (w["top"], w["x0"])):
                    if groups and abs(float(word["top"]) - float(groups[-1][-1]["top"])) <= 3:
                        groups[-1].append(word)
                    else:
                        groups.append([word])
                for group in groups:
                    group.sort(key=lambda w: float(w["x0"]))
                    raw = " ".join(str(w["text"]) for w in group).strip()
                    if not raw:
                        continue
                    clean, is_bullet, prefix = strip_bullet_prefix(raw)
                    sizes = [
                        float(w.get("size") or 0.0)
                        for w in group
                        if w.get("size")
                    ]
                    bbox: BBox = (
                        float(group[0]["x0"]),
                        min(float(w["top"]) for w in group),
                        float(group[-1]["x1"]),
                        max(float(w["bottom"]) for w in group),
                    )
                    logical.append(
                        LogicalLine(
                            text=clean,
                            raw_text=raw,
                            source_format="pdf",
                            extraction_source="pdfplumber",
                            is_bullet=is_bullet,
                            bullet_prefix=prefix,
                            font_size_pt=max(sizes) if sizes else None,
                            max_font_size_pt=max(sizes) if sizes else None,
                            pdf_page=page_index + 1,
                            pdf_bbox=bbox,
                            pdf_spans=[],
                        )
                    )
    except MissingDependencyError:
        raise
    except Exception as exc:
        raise CorruptDocumentError(
            "This PDF could not be opened by either PDF extractor. It may be "
            "corrupt or not a real PDF file.",
            details={"reason": str(exc)},
        ) from exc
    return logical


# ===========================================================================
# Task 07 - Reconstruction (PDF spans -> faithful DOCX) and in-place PDF
# text replacement.  Everything above (Task 03 extraction) is unchanged.
# ===========================================================================


class PdfEditError(ValueError):
    """File-level failure of a PDF edit/reconstruction operation."""

    code = "PDF_EDIT_FAILED"

    def __init__(self, message: str, details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.message = message
        self.details: Dict[str, Any] = dict(details or {})


def _strip_font_subset(font_name: Any) -> str:
    """``ABCDEF+Calibri-Bold`` -> ``Calibri-Bold``; non-strings -> ''."""
    if not isinstance(font_name, str):
        return ""
    return font_name.split("+")[-1].strip()


def _span_style_flags(span: Dict[str, Any]) -> Tuple[bool, bool]:
    """(bold, italic) from PyMuPDF flags, supplemented by font-name hints."""
    flags = int(span.get("flags") or 0)
    bold = bool(flags & 16)
    italic = bool(flags & 2)
    name = _strip_font_subset(span.get("font")).lower()
    if "bold" in name or "black" in name or "heavy" in name:
        bold = True
    if "italic" in name or "oblique" in name:
        italic = True
    return bold, italic


def _span_color_rgb(color: Any) -> Optional[Tuple[float, float, float]]:
    """sRGB int (PyMuPDF span colour) -> 0..1 RGB tuple; 0/black stays black."""
    try:
        value = int(color)
    except (TypeError, ValueError):
        return None
    return (
        ((value >> 16) & 255) / 255.0,
        ((value >> 8) & 255) / 255.0,
        (value & 255) / 255.0,
    )


def _base14_font(font_name: Any, flags: Any = 0) -> str:
    """Map a captured font to a PDF base-14 family for in-place insertion."""
    name = _strip_font_subset(font_name).lower()
    try:
        flag_value = int(flags or 0)
    except (TypeError, ValueError):
        flag_value = 0
    bold = bool(flag_value & 16) or "bold" in name or "black" in name
    italic = bool(flag_value & 2) or "italic" in name or "oblique" in name
    if any(token in name for token in ("courier", "mono", "consol", "code")):
        return "cobi" if bold and italic else "cobo" if bold else "coit" if italic else "cour"
    if any(token in name for token in ("times", "roman", "georgia", "garamond", "serif", "book")):
        return "tibi" if bold and italic else "tibo" if bold else "tiit" if italic else "tiro"
    return "hebi" if bold and italic else "hebo" if bold else "heit" if italic else "helv"


_NARROW_CHARS = set("iljtf.,:;'|!()[]")
_WIDE_CHARS = set("mwMW@")


def _estimate_text_width(
    text: str, fontsize: float, measurer: Any = None
) -> float:
    """Text width in points.  Uses ``measurer(text)`` when supplied (real
    path passes a PyMuPDF measurement); otherwise a deterministic
    per-character heuristic (pure-logic tests / last-resort fallback)."""
    if measurer is not None:
        return float(measurer(text))
    width = 0.0
    for ch in text:
        if ch == " ":
            factor = 0.28
        elif ch in _NARROW_CHARS:
            factor = 0.32
        elif ch in _WIDE_CHARS:
            factor = 0.85
        elif ch.isupper():
            factor = 0.65
        elif ch.isdigit():
            factor = 0.55
        else:
            factor = 0.52
        width += factor * float(fontsize)
    return width


def _would_overflow(
    new_text: str,
    bbox_width: float,
    fontsize: float,
    measurer: Any = None,
    tolerance: float = 1.02,
) -> bool:
    if bbox_width <= 0:
        return True
    return _estimate_text_width(new_text, fontsize, measurer) > bbox_width * tolerance


def _estimate_margins_pt(
    parsed: Dict[str, Any], all_spans: List[Dict[str, Any]]
) -> Tuple[Dict[str, float], bool]:
    """Estimate margins from span extents (PDF layout margins are None in
    Task 03 capture).  Returns (margins_pt, estimated_flag), clamped to
    [0.4in, 1.5in] per side.  Falls back to 0.7in sides when no spans."""
    layout = parsed.get("layout") if isinstance(parsed.get("layout"), dict) else {}
    page_w = float(layout.get("page_width_pt") or 612.0)
    page_h = float(layout.get("page_height_pt") or 792.0)
    min_pt, max_pt = 0.4 * 72.0, 1.5 * 72.0

    def clamp(value: float) -> float:
        return round(min(max(value, min_pt), max_pt), 2)

    if not all_spans:
        return {"top": 50.4, "bottom": 50.4, "left": 50.4, "right": 50.4}, True
    x0s = [float(s["bbox"][0]) for s in all_spans if s.get("bbox")]
    y0s = [float(s["bbox"][1]) for s in all_spans if s.get("bbox")]
    x1s = [float(s["bbox"][2]) for s in all_spans if s.get("bbox")]
    y1s = [float(s["bbox"][3]) for s in all_spans if s.get("bbox")]
    if not x0s:
        return {"top": 50.4, "bottom": 50.4, "left": 50.4, "right": 50.4}, True
    margins = {
        "left": clamp(min(x0s) * 0.9),
        "top": clamp(min(y0s) * 0.9),
        "right": clamp((page_w - max(x1s)) * 0.9),
        "bottom": clamp((page_h - max(y1s)) * 0.9),
    }
    return margins, True


def _join_span_texts(spans: List[Dict[str, Any]]) -> str:
    parts: List[str] = []
    previous: Optional[Dict[str, Any]] = None
    for span in spans:
        text = str(span.get("text") or "")
        if previous is not None and parts and text and not text[0].isspace():
            prev_bbox, bbox = previous.get("bbox") or [], span.get("bbox") or []
            size = max(float(previous.get("size") or 11), float(span.get("size") or 11), 1.0)
            if len(prev_bbox) == 4 and len(bbox) == 4 and float(bbox[0]) - float(prev_bbox[2]) > 0.25 * size:
                if not parts[-1].endswith((" ", "\t")):
                    parts.append(" ")
        parts.append(text)
        previous = span
    return "".join(parts)


def _group_spans_into_lines(spans: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Group a section's content spans back into visual lines, preserving
    Task 03's stored order (grouped by page/block/line, encounter order)."""
    groups: Dict[Tuple[Any, Any, Any], List[Dict[str, Any]]] = {}
    order: List[Tuple[Any, Any, Any]] = []
    for span in spans:
        key = (span.get("page"), span.get("block_no"), span.get("line_no"))
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(span)
    lines: List[Dict[str, Any]] = []
    for key in order:
        key_spans = groups[key]
        bboxes = [s["bbox"] for s in key_spans if s.get("bbox") and len(s["bbox"]) == 4]
        bbox = (
            [min(float(b[0]) for b in bboxes), min(float(b[1]) for b in bboxes),
             max(float(b[2]) for b in bboxes), max(float(b[3]) for b in bboxes)]
            if bboxes else None
        )
        lines.append({"spans": key_spans, "bbox": bbox, "text": _join_span_texts(key_spans)})
    return lines


def _infer_alignment(bbox: Optional[List[float]], page_width: float, margins: Dict[str, float]) -> str:
    if not bbox or page_width <= 0:
        return "left"
    x0, x1 = float(bbox[0]), float(bbox[2])
    centre = (x0 + x1) / 2.0
    if abs(centre - page_width / 2.0) <= 0.04 * page_width and (x1 - x0) < 0.6 * page_width:
        return "center"
    right_edge = page_width - float(margins.get("right") or 0.0)
    if abs(x1 - right_edge) <= 6.0 and x0 > 0.5 * page_width:
        return "right"
    return "left"


def _run_from_span(span: Dict[str, Any]) -> Dict[str, Any]:
    bold, italic = _span_style_flags(span)
    return {
        "text": str(span.get("text") or ""),
        "font_name": _strip_font_subset(span.get("font")) or None,
        "font_size_pt": float(span["size"]) if span.get("size") else None,
        "bold": bold,
        "italic": italic,
        "color": _span_color_rgb(span.get("color")),
    }


def _plan_reconstruction(parsed: Dict[str, Any]) -> Dict[str, Any]:
    """Pure planning step for reconstruction: turns a Task 03 parsed dict
    into an ordered paragraph plan (styles captured per run) plus metadata.
    No python-docx/PyMuPDF needed - this is what unit tests exercise."""
    if not isinstance(parsed, dict) or not isinstance(parsed.get("sections"), list):
        raise PdfEditError(
            "build_reconstructed_docx requires a Task 03 parsed-resume dict "
            "with a 'sections' list."
        )
    layout = parsed.get("layout") if isinstance(parsed.get("layout"), dict) else {}
    page_width = float(layout.get("page_width_pt") or 612.0)
    page_height = float(layout.get("page_height_pt") or 792.0)
    reasons: List[str] = []

    def add_reason(code: str) -> None:
        if code not in reasons:
            reasons.append(code)

    sections = [s for s in parsed["sections"] if isinstance(s, dict)]
    all_spans: List[Dict[str, Any]] = []
    for section in sections:
        sec_layout = section.get("layout") if isinstance(section.get("layout"), dict) else {}
        for span in sec_layout.get("spans") or []:
            if isinstance(span, dict):
                all_spans.append(span)
        for span in sec_layout.get("heading_spans") or []:
            if isinstance(span, dict):
                all_spans.append(span)

    # Body font/size: char-weighted mode across content spans.
    font_weights: Counter = Counter()
    size_weights: Counter = Counter()
    for span in all_spans:
        weight = min(len(str(span.get("text") or "")), 50)
        font = _strip_font_subset(span.get("font"))
        if font:
            font_weights[font] += weight
        if span.get("size"):
            size_weights[round(float(span["size"]) * 2) / 2] += weight
    body_font = font_weights.most_common(1)[0][0] if font_weights else "Calibri"
    body_size = size_weights.most_common(1)[0][0] if size_weights else 11.0
    # Strip style suffixes that python-docx font.name should not carry.
    clean_body_font = re_split_font_style(body_font)

    captured_margins = layout.get("margins_pt")
    if isinstance(captured_margins, dict) and all(
        captured_margins.get(k) is not None for k in ("top", "bottom", "left", "right")
    ):
        margins = {k: float(captured_margins[k]) for k in ("top", "bottom", "left", "right")}
    else:
        margins, margins_estimated = _estimate_margins_pt(parsed, all_spans)
        if margins_estimated:
            add_reason("MARGINS_ESTIMATED")
    if int(layout.get("columns_detected") or 1) > 1:
        add_reason("MULTI_COLUMN_SOURCE")
    for page in layout.get("pdf_pages") or []:
        if isinstance(page, dict) and int(page.get("image_count") or 0) > 0:
            add_reason("SOURCE_HAS_IMAGES")
            break
    extraction_sources = {
        (s.get("layout") or {}).get("extraction_source")
        for s in sections if isinstance(s.get("layout"), dict)
    }
    if "pdfplumber" in extraction_sources:
        add_reason("PDFPLUMBER_FALLBACK_SPANS")
    if parsed.get("source_format") not in (None, "pdf"):
        add_reason("SOURCE_NOT_PDF")

    paragraphs: List[Dict[str, Any]] = []
    for section in sections:
        sec_layout = section.get("layout") if isinstance(section.get("layout"), dict) else {}
        heading = section.get("heading")
        if heading:
            heading_spans = [
                s for s in (sec_layout.get("heading_spans") or []) if isinstance(s, dict)
            ]
            runs = [_run_from_span(s) for s in heading_spans if str(s.get("text") or "").strip()]
            if not runs:
                runs = [{
                    "text": str(heading), "font_name": clean_body_font,
                    "font_size_pt": round(body_size * 1.3, 1),
                    "bold": True, "italic": False, "color": None,
                }]
                add_reason("HEADING_STYLE_UNCAPTURED")
            heading_bbox = None
            hb = [s["bbox"] for s in heading_spans if s.get("bbox") and len(s["bbox"]) == 4]
            if hb:
                heading_bbox = [min(float(b[0]) for b in hb), min(float(b[1]) for b in hb),
                                max(float(b[2]) for b in hb), max(float(b[3]) for b in hb)]
            paragraphs.append({
                "kind": "heading",
                "section_id": section.get("section_id"),
                "section_type": section.get("section_type"),
                "runs": runs,
                "alignment": _infer_alignment(heading_bbox, page_width, margins),
                "line_spacing": None,
            })
        spans = [s for s in (sec_layout.get("spans") or []) if isinstance(s, dict)]
        if spans:
            for line in _group_spans_into_lines(spans):
                raw_text = line["text"].strip()
                if not raw_text:
                    continue
                clean, is_bullet, _prefix = strip_bullet_prefix(raw_text)
                runs = [_run_from_span(s) for s in line["spans"]]
                # Drop/replace the bullet glyph run text when using a real
                # list style; glyph may be its own span or a span prefix.
                if is_bullet:
                    runs = _strip_bullet_from_runs(runs)
                bbox = line["bbox"]
                max_size = max(
                    (float(s.get("size") or 0) for s in line["spans"]), default=0.0
                )
                line_spacing = None
                if bbox and max_size > 0:
                    ratio = (float(bbox[3]) - float(bbox[1])) / max_size
                    if 0.8 <= ratio <= 2.0:
                        line_spacing = round(min(max(ratio, 1.0), 1.6), 2)
                paragraphs.append({
                    "kind": "bullet" if is_bullet else "body",
                    "section_id": section.get("section_id"),
                    "section_type": section.get("section_type"),
                    "runs": runs,
                    "alignment": _infer_alignment(bbox, page_width, margins),
                    "line_spacing": line_spacing,
                })
        else:
            # No captured spans (pdfplumber fallback already has bboxes but
            # no spans, or a stripped/public parsed dict): section text lines
            # with default body styling.  Fidelity loss is reported.
            if sec_layout.get("source_format") == "pdf":
                add_reason("SPAN_STYLES_MISSING")
            for raw_line in str(section.get("text") or "").splitlines():
                text = raw_line.strip()
                if not text:
                    continue
                clean, is_bullet, _prefix = strip_bullet_prefix(text)
                paragraphs.append({
                    "kind": "bullet" if is_bullet else "body",
                    "section_id": section.get("section_id"),
                    "section_type": section.get("section_type"),
                    "runs": [{
                        "text": clean if is_bullet else text,
                        "font_name": clean_body_font,
                        "font_size_pt": body_size,
                        "bold": False, "italic": False, "color": None,
                    }],
                    "alignment": "left",
                    "line_spacing": None,
                })

    approximate = bool(reasons)
    return {
        "paragraphs": paragraphs,
        "page_width_pt": page_width,
        "page_height_pt": page_height,
        "margins_pt": margins,
        "body_font": clean_body_font,
        "body_size_pt": body_size,
        "approximate": approximate,
        "approximate_reasons": reasons,
        "columns_detected": int(layout.get("columns_detected") or 1),
        "source_page_count": layout.get("page_count"),
    }


def re_split_font_style(font_name: str) -> str:
    """``Calibri-Bold``/``TimesNewRomanPSMT`` -> base family for font.name."""
    base = _strip_font_subset(font_name)
    for suffix in ("-Bold", "-Italic", "-Oblique", ",Bold", ",Italic", "PSMT", "PS-BoldMT", "PS-ItalicMT"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
            break
    for token in ("-BoldMT", "-Bold", "-Italic", "BoldMT", "Bold", "ItalicMT", "Italic", "MT"):
        if base.endswith(token) and len(base) > len(token) + 2:
            base = base[: -len(token)]
            break
    return base.strip() or "Calibri"


def _strip_bullet_from_runs(runs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Remove a leading bullet glyph from run texts (in place copy)."""
    cleaned = [dict(run) for run in runs]
    for run in cleaned:
        text = str(run.get("text") or "")
        stripped = text.lstrip()
        if stripped[:1] in "•·▪▸►◦●○✓✔*-" and (len(stripped) == 1 or stripped[1:2] in " \t"):
            run["text"] = stripped[1:].lstrip()
            # Preserve leading whitespace of the first run (usually none).
            if not run["text"].strip():
                continue
            break
        if stripped:
            break
    return [run for run in cleaned if str(run.get("text") or "")]


def _load_docx_module() -> Any:
    try:
        import docx

        return docx
    except ImportError as exc:
        raise MissingDependencyError(
            "python-docx is required to reconstruct a DOCX from a PDF but "
            "is not installed. Install it (see requirements.txt: "
            "python-docx) and retry.",
            details={"package": "python-docx"},
        ) from exc


def build_reconstructed_docx(parsed_resume: Dict[str, Any], out_path: PathLike) -> Dict[str, Any]:
    """Rebuild a faithful DOCX from a Task 03 PDF parsed-resume dict.

    Mirrors captured fonts/sizes/bold/italic/colour, inferred alignment,
    section order (``sections[]``) and bullet lines (real list paragraphs
    where the style exists).  Page size comes from the source layout;
    margins are estimated from span extents (Task 03 captures no PDF
    margins) and any estimation sets ``approximate=True``.

    Returns ``{path, approximate, warnings: [{code, message}],
    metadata: {source_format, source_page_count, columns_detected,
    sections_written, paragraphs_written, approximate_reasons,
    body_font, body_size_pt}}``.  Never claims pixel-identical fidelity
    (AGENTS.md section 3A): graphics/photos/icons are not reconstructed.
    """
    plan = _plan_reconstruction(parsed_resume)
    docx = _load_docx_module()
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches, Pt, RGBColor

    document = docx.Document()
    section_obj = document.sections[0]
    section_obj.page_width = Inches(plan["page_width_pt"] / 72.0)
    section_obj.page_height = Inches(plan["page_height_pt"] / 72.0)
    margins = plan["margins_pt"]
    section_obj.top_margin = Inches(float(margins["top"]) / 72.0)
    section_obj.bottom_margin = Inches(float(margins["bottom"]) / 72.0)
    section_obj.left_margin = Inches(float(margins["left"]) / 72.0)
    section_obj.right_margin = Inches(float(margins["right"]) / 72.0)

    styles = document.styles
    try:
        normal = styles["Normal"]
        normal.font.name = plan["body_font"]
        normal.font.size = Pt(float(plan["body_size_pt"]))
    except Exception:
        normal = None

    alignment_map = {
        "left": WD_ALIGN_PARAGRAPH.LEFT,
        "center": WD_ALIGN_PARAGRAPH.CENTER,
        "right": WD_ALIGN_PARAGRAPH.RIGHT,
    }
    list_bullet_available = _style_exists(styles, "List Bullet")
    heading_available = _style_exists(styles, "Heading 1")
    warnings: List[Dict[str, str]] = []
    if plan["approximate"]:
        warnings.append({
            "code": "RECONSTRUCTION_APPROXIMATE",
            "message": (
                "This DOCX was reconstructed from extracted PDF geometry "
                "and is approximate (fonts/sizes/order mirrored; graphics, "
                "icons and exact spacing are not reproduced). Reasons: "
                + ", ".join(plan["approximate_reasons"]) + "."
            ),
        })
    if not list_bullet_available:
        warnings.append({
            "code": "LIST_STYLE_UNAVAILABLE",
            "message": (
                "The 'List Bullet' paragraph style is unavailable, so "
                "bullets were written as plain paragraphs."
            ),
        })

    written_sections: set = set()
    for para_plan in plan["paragraphs"]:
        if para_plan.get("section_id"):
            written_sections.add(para_plan["section_id"])
        if para_plan["kind"] == "heading":
            style_name = "Heading 1" if heading_available else "Normal"
        elif para_plan["kind"] == "bullet" and list_bullet_available:
            style_name = "List Bullet"
        else:
            style_name = "Normal"
        try:
            paragraph = document.add_paragraph(style=style_name)
        except Exception:
            paragraph = document.add_paragraph()
        paragraph.alignment = alignment_map.get(para_plan.get("alignment") or "left", WD_ALIGN_PARAGRAPH.LEFT)
        if para_plan.get("line_spacing"):
            paragraph.paragraph_format.line_spacing = float(para_plan["line_spacing"])
        for run_index, run_plan in enumerate(para_plan["runs"]):
            run_text = str(run_plan.get("text") or "")
            if (
                para_plan["kind"] == "bullet"
                and not list_bullet_available
                and run_index == 0
                and run_text.strip()
            ):
                # Plan stripped the captured glyph expecting a real list
                # style; restore it as text when that style is unavailable.
                run_text = "• " + run_text.lstrip()
            run = paragraph.add_run(run_text)
            font = run.font
            if run_plan.get("font_name"):
                font.name = re_split_font_style(str(run_plan["font_name"]))
            if run_plan.get("font_size_pt"):
                font.size = Pt(float(run_plan["font_size_pt"]))
            font.bold = bool(run_plan.get("bold"))
            font.italic = bool(run_plan.get("italic"))
            color = run_plan.get("color")
            if color is not None:
                try:
                    font.color.rgb = RGBColor(
                        int(float(color[0]) * 255),
                        int(float(color[1]) * 255),
                        int(float(color[2]) * 255),
                    )
                except Exception:
                    pass
        if para_plan["kind"] == "heading" and not heading_available:
            for run in paragraph.runs:
                run.bold = True

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    document.save(str(out))
    return {
        "path": str(out),
        "approximate": bool(plan["approximate"]),
        "warnings": warnings,
        "metadata": {
            "source_format": parsed_resume.get("source_format"),
            "source_page_count": plan["source_page_count"],
            "columns_detected": plan["columns_detected"],
            "sections_written": len(written_sections),
            "paragraphs_written": len(plan["paragraphs"]),
            "approximate_reasons": list(plan["approximate_reasons"]),
            "body_font": plan["body_font"],
            "body_size_pt": plan["body_size_pt"],
        },
    }


def _style_exists(styles: Any, name: str) -> bool:
    try:
        return styles[name] is not None
    except Exception:
        return False


def _measure_width_fitz(fitz_module: Any, text: str, base14: str, fontsize: float) -> float:
    """Accurate text width via PyMuPDF (module helper, then Font fallback)."""
    getter = getattr(fitz_module, "get_text_length", None)
    if callable(getter):
        try:
            return float(getter(text, fontname=base14, fontsize=float(fontsize)))
        except Exception:
            pass
    font = fitz_module.Font(fontname=base14)
    return float(font.text_length(text, fontsize=float(fontsize)))


def _rect_from_bbox(bbox: Any) -> Optional[List[float]]:
    if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
        try:
            return [float(v) for v in bbox]
        except (TypeError, ValueError):
            return None
    if isinstance(bbox, dict):
        vals = [bbox.get("x0"), bbox.get("y0"), bbox.get("x1"), bbox.get("y1")]
        try:
            return [float(v) for v in vals]
        except (TypeError, ValueError):
            return None
    return None


def replace_text_in_pdf(
    pdf_path: PathLike,
    out_path: PathLike,
    replacements: Sequence[Dict[str, Any]],
) -> Dict[str, Any]:
    """Guarded in-place PDF text replacement (redact + insert).

    Each replacement is ``{old, new, page?, bbox?, span?}`` (``page`` is
    1-based; ``span`` may be a Task 03 span dict supplying font/size/
    origin/colour).  A replacement is applied only when its measured width
    fits the target box (2% tolerance) and it is single-line; otherwise it
    is reported ``applied=False`` with code ``overflow_risk`` /
    ``multiline_not_supported`` / ``not_found`` and nothing is redacted
    for it - this function never silently overflows text.  Each item
    replaces the first unclaimed occurrence of ``old``.

    The input file is never saved over; output goes to ``out_path``
    (which must differ) and is always written, even if no item applied
    (an unchanged copy).  Returns ``{path, results: [{old, new, page,
    applied, code, reason, ...}], applied_count, skipped_count}``.
    File-level problems raise the Task 03 typed errors
    (:class:`EncryptedPdfError`, :class:`CorruptDocumentError`,
    :class:`MissingDependencyError`).
    """
    source = Path(pdf_path)
    target = Path(out_path)
    if source.resolve() == target.resolve():
        raise PdfEditError(
            "Output path must differ from the input PDF path - originals "
            "are immutable."
        )
    if replacements is None:
        replacements = []
    fitz_module = _load_fitz()
    results: List[Dict[str, Any]] = []
    planned: List[Dict[str, Any]] = []
    claimed: set = set()

    with open_pdf_document(source) as doc:
        page_count = len(doc)

        def find_rect(item: Dict[str, Any]) -> Tuple[Optional[Any], Optional[int]]:
            bbox = _rect_from_bbox(item.get("bbox"))
            span = item.get("span") if isinstance(item.get("span"), dict) else {}
            if bbox is None and span:
                bbox = _rect_from_bbox(span.get("bbox"))
            page_value = item.get("page", span.get("page") if span else None)
            if bbox is not None:
                page_no = int(page_value) if page_value else 1
                if not (1 <= page_no <= page_count):
                    return None, None
                rect = fitz_module.Rect(*bbox)
                return rect, page_no
            pages_to_try = (
                [int(page_value)] if page_value else list(range(1, page_count + 1))
            )
            for page_no in pages_to_try:
                if not (1 <= page_no <= page_count):
                    continue
                page = doc.load_page(page_no - 1)
                for rect in page.search_for(str(item.get("old") or "")):
                    key = (
                        page_no,
                        round(float(rect.x0), 1), round(float(rect.y0), 1),
                        round(float(rect.x1), 1), round(float(rect.y1), 1),
                    )
                    if key not in claimed:
                        return rect, page_no
            return None, None

        for item in replacements:
            if not isinstance(item, dict):
                results.append({
                    "old": None, "new": None, "page": None, "applied": False,
                    "code": "invalid_replacement",
                    "reason": "Replacement item is not an object.",
                })
                continue
            old_text = item.get("old")
            new_text = item.get("new")
            base_result: Dict[str, Any] = {
                "old": old_text, "new": new_text, "page": item.get("page"),
                "applied": False,
            }
            if not isinstance(old_text, str) or not old_text.strip() \
                    or not isinstance(new_text, str) or not new_text.strip():
                results.append({**base_result, "code": "invalid_replacement",
                                "reason": "old and new must be non-empty strings."})
                continue
            if "\n" in new_text.strip():
                results.append({**base_result, "code": "multiline_not_supported",
                                "reason": "In-place PDF replacement supports "
                                          "single-line text only; use DOCX "
                                          "reconstruction for multi-line edits."})
                continue
            rect, page_no = find_rect(item)
            if rect is None:
                results.append({**base_result, "code": "not_found",
                                "reason": "Target text was not found."})
                continue
            span = item.get("span") if isinstance(item.get("span"), dict) else {}
            font_name = item.get("font") or span.get("font") or "helv"
            flags = item.get("flags", span.get("flags", 0))
            base14 = _base14_font(font_name, flags)
            rect_height = float(rect.y1 - rect.y0)
            fontsize = float(item.get("size") or span.get("size") or max(rect_height * 0.75, 6.0))
            try:
                new_width = _measure_width_fitz(fitz_module, new_text, base14, fontsize)
            except Exception:
                new_width = _estimate_text_width(new_text, fontsize)
            rect_width = float(rect.x1 - rect.x0)
            if _would_overflow(
                new_text, rect_width, fontsize,
                measurer=lambda t: _measure_width_fitz(fitz_module, t, base14, fontsize),
            ):
                results.append({
                    **base_result, "page": page_no, "code": "overflow_risk",
                    "reason": (
                        f"Replacement measures {new_width:.1f}pt wide but the "
                        f"target box is {rect_width:.1f}pt; refusing to "
                        "overflow the layout. Use DOCX reconstruction/editing "
                        "for this change."
                    ),
                    "new_width_pt": round(new_width, 2),
                    "bbox_width_pt": round(rect_width, 2),
                })
                continue
            key = (page_no, round(float(rect.x0), 1), round(float(rect.y0), 1),
                   round(float(rect.x1), 1), round(float(rect.y1), 1))
            if key in claimed:
                results.append({**base_result, "page": page_no,
                                "code": "duplicate_target",
                                "reason": "Target box already claimed by an "
                                          "earlier replacement."})
                continue
            claimed.add(key)
            origin = span.get("origin") if isinstance(span, dict) else None
            if isinstance(origin, (list, tuple)) and len(origin) == 2:
                insert_point = (float(origin[0]), float(origin[1]))
            else:
                insert_point = (float(rect.x0), float(rect.y1) - fontsize * 0.18)
            color_value = _span_color_rgb(span.get("color")) if span else None
            plan_entry = {
                "page_no": page_no, "rect": fitz_module.Rect(rect),
                "new": new_text, "base14": base14, "fontsize": fontsize,
                "point": insert_point,
                "color": color_value or (0.0, 0.0, 0.0),
                "result_index": len(results),
            }
            planned.append(plan_entry)
            results.append({
                **base_result, "page": page_no, "applied": True, "code": "OK",
                "reason": "Replaced in place (width fits target box).",
                "new_width_pt": round(new_width, 2),
                "bbox_width_pt": round(rect_width, 2),
            })

        # Redact-then-insert per affected page (rects were all collected
        # before any redaction, so coordinates stay valid).
        by_page: Dict[int, List[Dict[str, Any]]] = {}
        for entry in planned:
            by_page.setdefault(entry["page_no"], []).append(entry)
        for page_no, entries in by_page.items():
            page = doc.load_page(page_no - 1)
            for entry in entries:
                try:
                    page.add_redact_annot(entry["rect"])
                except TypeError:
                    page.add_redact_annot(entry["rect"], fill=(1, 1, 1))
            try:
                page.apply_redactions()
            except TypeError:
                page.apply_redactions(images=fitz_module.PDF_REDACT_IMAGE_NONE)
            for entry in entries:
                page.insert_text(
                    entry["point"], entry["new"],
                    fontname=entry["base14"], fontsize=entry["fontsize"],
                    color=entry["color"],
                )
        target.parent.mkdir(parents=True, exist_ok=True)
        doc.save(str(target))

    return {
        "path": str(target),
        "results": results,
        "applied_count": sum(1 for r in results if r.get("applied")),
        "skipped_count": sum(1 for r in results if not r.get("applied")),
    }
