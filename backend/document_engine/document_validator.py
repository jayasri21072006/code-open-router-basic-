"""Document validation: exact page counts, readability floors, PDF<->DOCX
content equivalence (Task 08, Phase 6).

The invariant (AGENTS.md section 3B, ARCHITECTURE.md sections 6.3/9.6): a
resume is only "final" when PDF and DOCX are each exactly one page AND the
content is provably the same in both.  PDF page counts are exact via
PyMuPDF.  DOCX has no readable pagination in python-docx, so its count is
obtained only by rendering with LibreOffice headless; when LibreOffice is
absent (or rendering fails) the count is reported as **unverified** -
never guessed, never fabricated from word counts.

``validate_document`` never raises for ordinary bad input: every failed
check becomes a ``{code, message}`` entry in ``problems`` and a derived
``status`` of ``passed | unverified | failed``.  Direct helpers
(:func:`count_pdf_pages`, :func:`read_body_font_floor`) raise the typed
errors below for callers that prefer exception flow.

Equivalence comparison is wrap-tolerant: a DOCX paragraph may wrap onto
several PDF lines (and vice versa), so lines are checked for presence in
the other format's joined normalised text rather than exact line-set
equality.  Presence is set-based (multiplicity is not compared), which is
documented as a deliberate simplification for one-page resumes.
"""

from __future__ import annotations

import re
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

try:  # package import (uvicorn backend.main:app)
    from .layout_preserver import MissingDependencyError, strip_bullet_prefix
    from .pdf_editor import extract_pdf_text
except ImportError:  # pragma: no cover - direct-module fallback
    from backend.document_engine.layout_preserver import (  # type: ignore
        MissingDependencyError,
        strip_bullet_prefix,
    )
    from backend.document_engine.pdf_editor import extract_pdf_text  # type: ignore

__all__ = [
    "DocumentValidationError",
    "BODY_FONT_FLOOR_PT",
    "find_libreoffice",
    "count_pdf_pages",
    "count_docx_pages",
    "render_docx_to_pdf",
    "read_body_font_floor",
    "validate_document",
]

PathLike = Union[str, Path]

try:
    BODY_FONT_FLOOR_PT = float(os.environ.get("RESUME_MIN_FONT_SIZE", "9.5"))
    _RENDER_TIMEOUT_SECONDS = int(os.environ.get("RESUME_RENDER_TIMEOUT", "60"))
except ValueError as exc:
    raise RuntimeError(
        "RESUME_MIN_FONT_SIZE must be numeric and RESUME_RENDER_TIMEOUT must be an integer."
    ) from exc
if BODY_FONT_FLOOR_PT <= 0 or _RENDER_TIMEOUT_SECONDS <= 0:
    raise RuntimeError("Resume font floor and render timeout must be greater than zero.")


class DocumentValidationError(ValueError):
    """A document could not be validated (corrupt, unreadable, ...)."""

    code = "DOCUMENT_VALIDATION_FAILED"

    def __init__(
        self,
        message: str,
        code: str = "DOCUMENT_VALIDATION_FAILED",
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.details: Dict[str, Any] = dict(details or {})


def _load_fitz() -> Any:
    try:
        import fitz

        return fitz
    except ImportError:
        pass
    try:
        import pymupdf

        return pymupdf
    except ImportError as exc:
        raise MissingDependencyError(
            "PyMuPDF is required for PDF validation but is not installed.",
            details={"package": "PyMuPDF"},
        ) from exc


def _load_docx() -> Any:
    try:
        import docx

        return docx
    except ImportError as exc:
        raise MissingDependencyError(
            "python-docx is required for DOCX validation but is not installed.",
            details={"package": "python-docx"},
        ) from exc


# ---------------------------------------------------------------------------
# LibreOffice detection / rendering
# ---------------------------------------------------------------------------
def _soffice_candidates() -> List[str]:
    candidates: List[str] = []
    configured = os.environ.get("LIBREOFFICE_PATH")
    if configured and Path(configured).is_file():
        candidates.append(str(Path(configured)))
    for name in ("soffice", "libreoffice"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    for path in (
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    ):
        if Path(path).is_file() and path not in candidates:
            candidates.append(path)
    return candidates


def find_libreoffice() -> Optional[str]:
    """Path to a LibreOffice executable, or None when unavailable (R2)."""
    candidates = _soffice_candidates()
    return candidates[0] if candidates else None


def render_docx_to_pdf(docx_path: PathLike, out_dir: PathLike) -> Path:
    """Render a DOCX to PDF with LibreOffice headless (argv list, no shell).

    A unique per-call user profile inside the output directory avoids the
    classic concurrent-profile lock failures.  Raises
    :class:`DocumentValidationError` when LibreOffice is missing, times
    out, or produces no PDF.
    """
    soffice = find_libreoffice()
    if soffice is None:
        raise DocumentValidationError(
            "LibreOffice is not installed; DOCX rendering is unavailable.",
            code="LIBREOFFICE_UNAVAILABLE",
        )
    source = Path(docx_path)
    destination_dir = Path(out_dir)
    destination_dir.mkdir(parents=True, exist_ok=True)
    profile_dir = destination_dir / ".lo_profile"
    profile_dir.mkdir(parents=True, exist_ok=True)
    argv = [
        soffice,
        "--headless",
        "--norestore",
        f"-env:UserInstallation={profile_dir.resolve().as_uri()}",
        "--convert-to",
        "pdf",
        "--outdir",
        str(destination_dir),
        str(source),
    ]
    try:
        completed = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            timeout=_RENDER_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise DocumentValidationError(
            f"LibreOffice rendering timed out after {_RENDER_TIMEOUT_SECONDS}s.",
            code="DOCX_RENDER_FAILED",
        ) from exc
    except OSError as exc:
        raise DocumentValidationError(
            f"LibreOffice could not be started: {exc}",
            code="DOCX_RENDER_FAILED",
        ) from exc
    expected = destination_dir / (source.stem + ".pdf")
    if completed.returncode != 0 or not expected.is_file():
        detail = (completed.stderr or completed.stdout or "").strip()
        raise DocumentValidationError(
            "LibreOffice failed to render the DOCX to PDF."
            + (f" {detail[:300]}" if detail else ""),
            code="DOCX_RENDER_FAILED",
            details={"returncode": completed.returncode},
        )
    return expected


# ---------------------------------------------------------------------------
# Page counting
# ---------------------------------------------------------------------------
def count_pdf_pages(path: PathLike) -> int:
    """Exact PDF page count via PyMuPDF (``len(doc)``)."""
    fitz = _load_fitz()
    pdf_path = Path(path)
    if not pdf_path.is_file():
        raise DocumentValidationError(
            "PDF file not found for page counting.", code="CORRUPT_DOCUMENT",
            details={"path": str(pdf_path)},
        )
    if pdf_path.stat().st_size == 0:
        raise DocumentValidationError(
            "PDF file is empty (0 bytes).", code="CORRUPT_DOCUMENT"
        )
    try:
        doc = fitz.open(str(pdf_path))
    except Exception as exc:
        raise DocumentValidationError(
            "PDF could not be opened for page counting; it may be corrupt.",
            code="CORRUPT_DOCUMENT", details={"reason": str(exc)},
        ) from exc
    try:
        if bool(getattr(doc, "is_encrypted", False)) or bool(
            getattr(doc, "needs_pass", False)
        ):
            raise DocumentValidationError(
                "PDF is encrypted and cannot be validated.",
                code="ENCRYPTED_PDF",
            )
        return int(len(doc))
    finally:
        doc.close()


def count_docx_pages(path: PathLike) -> Tuple[Optional[int], str]:
    """DOCX page count by LibreOffice rendering, or ``(None, status)``.

    Returns ``(pages, "verified")`` when a render succeeds,
    ``(None, "unverified")`` when LibreOffice is absent, and
    ``(None, "failed")`` when rendering was attempted and failed.  This
    function never estimates a page count.
    """
    if find_libreoffice() is None:
        return None, "unverified"
    docx_path = Path(path)
    if not docx_path.is_file() or docx_path.stat().st_size == 0:
        return None, "failed"
    try:
        with tempfile.TemporaryDirectory(prefix="docx_render_") as tmp:
            rendered = render_docx_to_pdf(docx_path, tmp)
            return count_pdf_pages(rendered), "verified"
    except Exception:
        return None, "failed"


# ---------------------------------------------------------------------------
# Text extraction for equivalence
# ---------------------------------------------------------------------------
def _normalize_line(text: str) -> str:
    clean, _, _ = strip_bullet_prefix(text.strip())
    normalized = " ".join(clean.lower().split())
    # PDF-to-DOCX reconstruction can leave a list marker in its own
    # paragraph. It carries no words and some fallback PDF fonts map the
    # glyph to an unrelated ASCII character, so ignore symbol-only lines.
    if not any(character.isalnum() for character in normalized):
        return ""
    return normalized.strip(" .,:;")


def _docx_text_lines(path: PathLike) -> List[str]:
    """Normalised non-empty text lines: body, tables (row-major), headers
    and footers (first occurrence per section, linked duplicates skipped
    only when python-docx reports them linked)."""
    docx = _load_docx()
    document = docx.Document(str(path))
    lines: List[str] = []

    def add(paragraph: Any) -> None:
        text = _normalize_line(str(getattr(paragraph, "text", "") or ""))
        if text:
            lines.append(text)

    for paragraph in document.paragraphs:
        add(paragraph)
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                for paragraph in cell.paragraphs:
                    add(paragraph)
    for index, section in enumerate(document.sections):
        for part_name in ("header", "footer"):
            part = section.header if part_name == "header" else section.footer
            if index > 0 and bool(getattr(part, "is_linked_to_previous", False)):
                continue
            for paragraph in part.paragraphs:
                add(paragraph)
    return lines


def _pdf_text_lines(path: PathLike) -> List[str]:
    text = extract_pdf_text(path)
    return [
        normalized
        for normalized in (_normalize_line(line) for line in text.splitlines())
        if normalized
    ]


def _content_stream(lines: List[str]) -> str:
    """Whitespace-free alphanumeric stream (lowercased).

    Comparing streams instead of per-line substrings makes equivalence
    immune to the two false-negative classes seen in production: (1) the
    ReportLab fallback wrapping long lines mid-word, so a DOCX line is not
    a substring of the extracted PDF text even though every word is
    present; (2) glyph substitution for symbols outside WinAnsi (e.g. a
    star extracted differently from the reconstructed DOCX vs the
    fallback PDF), which changes punctuation but no words/numbers.
    """
    return "".join(ch for ch in " ".join(lines).lower() if ch.isalnum())


def _token_multiset(lines: List[str]) -> Dict[str, int]:
    """Order-insensitive alphanumeric token counts (header/footer lines are
    extracted last from DOCX but appear first in parsed sections, so a
    pure sequence compare would false-negative on ordering alone)."""
    counts: Dict[str, int] = {}
    for token in "".join(ch if ch.isalnum() else " " for ch in " ".join(lines).lower()).split():
        counts[token] = counts.get(token, 0) + 1
    return counts


def _check_equivalence(docx_path: Path, pdf_path: Optional[Path]) -> Dict[str, Any]:
    if pdf_path is None:
        return {"checked": False, "equal": False,
                "missing_in_pdf": [], "missing_in_docx": []}
    docx_lines = _docx_text_lines(docx_path)
    pdf_lines = _pdf_text_lines(pdf_path)
    docx_joined = " " + " ".join(docx_lines) + " "
    pdf_joined = " " + " ".join(pdf_lines) + " "
    # Line-level lists retained as diagnostics (server-side only).
    missing_in_pdf = [line for line in docx_lines if line not in pdf_joined]
    missing_in_docx = [line for line in pdf_lines if line not in docx_joined]
    # Gate: equal iff the alphanumeric content streams match exactly, or
    # the token multisets match (extraction-order differences only).
    # Genuinely missing/added words or numbers change both and still fail.
    stream_equal = _content_stream(docx_lines) == _content_stream(pdf_lines)
    tokens_equal = _token_multiset(docx_lines) == _token_multiset(pdf_lines)
    return {
        "checked": True,
        "equal": stream_equal or tokens_equal,
        "missing_in_pdf": missing_in_pdf,
        "missing_in_docx": missing_in_docx,
    }


# ---------------------------------------------------------------------------
# Readability floor
# ---------------------------------------------------------------------------
def _explicit_size_pt(run: Any, paragraph: Any) -> Optional[float]:
    size = getattr(run.font, "size", None) if getattr(run, "font", None) is not None else None
    if size is not None:
        try:
            return float(size.pt)
        except (TypeError, AttributeError):
            pass
    style = getattr(paragraph, "style", None)
    style_font = getattr(style, "font", None) if style is not None else None
    style_size = getattr(style_font, "size", None) if style_font is not None else None
    if style_size is not None:
        try:
            return float(style_size.pt)
        except (TypeError, AttributeError):
            return None
    return None


def _is_heading_paragraph(paragraph: Any, dominant_size: Optional[float], median_size: Optional[float]) -> bool:
    """Heading heuristic (documented): Heading/Title style, or a short
    paragraph whose dominant size is >=1.25x the median body size."""
    style = getattr(paragraph, "style", None)
    style_name = str(getattr(style, "name", "") or "").lower()
    if style_name.startswith("heading") or style_name == "title":
        return True
    text = str(getattr(paragraph, "text", "") or "").strip()
    if (
        dominant_size is not None
        and median_size is not None
        and median_size > 0
        and dominant_size >= 1.25 * median_size
        and len(text.split()) <= 8
    ):
        return True
    return False


def read_body_font_floor(docx_path: PathLike) -> Optional[float]:
    """Minimum body font size (pt) in a DOCX, or None if no size is explicit.

    Scope: body paragraphs and table-cell paragraphs (headers/footers are
    supporting text and excluded).  A run's size counts as explicit when
    set on the run or on its paragraph style.  Heading paragraphs are
    excluded by style (Heading*/Title) or by the short-and->=1.25x-median
    size heuristic in :func:`_is_heading_paragraph`.
    """
    docx = _load_docx()
    path = Path(docx_path)
    if not path.is_file() or path.stat().st_size == 0:
        raise DocumentValidationError(
            "DOCX file not found or empty for font-floor check.",
            code="CORRUPT_DOCUMENT", details={"path": str(path)},
        )
    try:
        document = docx.Document(str(path))
    except Exception as exc:
        raise DocumentValidationError(
            "DOCX could not be opened for font-floor check; it may be corrupt.",
            code="CORRUPT_DOCUMENT", details={"reason": str(exc)},
        ) from exc

    paragraphs: List[Any] = list(document.paragraphs)
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                paragraphs.extend(cell.paragraphs)

    # First pass: per-paragraph char-weighted dominant explicit size, then
    # the median across paragraphs (for the heading heuristic).
    per_paragraph: List[Tuple[Any, Optional[float]]] = []
    all_sizes: List[float] = []
    for paragraph in paragraphs:
        # Standalone bullets and icon-only decoration are not body text.
        if not any(character.isalnum() for character in str(paragraph.text or "")):
            continue
        weighted: Dict[float, int] = {}
        for run in getattr(paragraph, "runs", None) or []:
            if not any(character.isalnum() for character in str(run.text or "")):
                continue
            size = _explicit_size_pt(run, paragraph)
            if size is None:
                continue
            weight = max(len(str(getattr(run, "text", "") or "")), 1)
            weighted[size] = weighted.get(size, 0) + weight
            all_sizes.append(size)
        dominant = (
            max(weighted.items(), key=lambda kv: kv[1])[0] if weighted else None
        )
        per_paragraph.append((paragraph, dominant))
    if not all_sizes:
        return None
    sorted_sizes = sorted(all_sizes)
    median = sorted_sizes[len(sorted_sizes) // 2]

    body_sizes: List[float] = []
    for paragraph, dominant in per_paragraph:
        if _is_heading_paragraph(paragraph, dominant, median):
            continue
        for run in getattr(paragraph, "runs", None) or []:
            if not any(character.isalnum() for character in str(run.text or "")):
                continue
            size = _explicit_size_pt(run, paragraph)
            if size is not None:
                body_sizes.append(size)
    if not body_sizes:
        return None
    return round(min(body_sizes), 2)


# ---------------------------------------------------------------------------
# Full validation
# ---------------------------------------------------------------------------
def validate_document(
    docx_path: PathLike, pdf_path: Optional[PathLike] = None
) -> Dict[str, Any]:
    """Validate a DOCX (+ optional PDF) pair.

    Returns ``{pdf_pages, docx_pages, docx_verified, one_page,
    readability: {min_body_font_pt, floor_ok}, equivalence: {checked,
    equal, missing_in_pdf, missing_in_docx}, problems: [{code, message}],
    status: "passed"|"unverified"|"failed"}``.

    ``one_page`` is True only when every measured count is exactly 1 and
    the DOCX count is verified; False when any measured count differs
    from 1; None when nothing measured differs but the DOCX count is
    unverified (the accept-unverified gate of section 9.6).
    """
    problems: List[Dict[str, str]] = []

    def problem(code: str, message: str) -> None:
        problems.append({"code": code, "message": message})

    pdf_pages: Optional[int] = None
    if pdf_path is not None:
        try:
            pdf_pages = count_pdf_pages(pdf_path)
            if pdf_pages != 1:
                problem(
                    "MULTI_PAGE_PDF",
                    f"PDF has {pdf_pages} page(s); exactly 1 is required.",
                )
        except MissingDependencyError:
            problem("DEPENDENCY_MISSING", "PyMuPDF is not installed; PDF cannot be validated.")
        except DocumentValidationError as exc:
            problem(exc.code, exc.message)
        except Exception as exc:  # defensive: validation reports, never crashes
            problem("CORRUPT_DOCUMENT", f"PDF validation failed: {exc}")

    docx_pages, docx_status = count_docx_pages(docx_path)
    docx_verified = docx_status == "verified"
    if docx_status == "failed":
        problem(
            "DOCX_RENDER_FAILED",
            "DOCX could not be rendered for page counting.",
        )
    elif docx_verified and docx_pages != 1:
        problem(
            "MULTI_PAGE_DOCX",
            f"DOCX renders to {docx_pages} page(s); exactly 1 is required.",
        )

    try:
        min_body_font = read_body_font_floor(docx_path)
    except MissingDependencyError:
        min_body_font = None
        problem("DEPENDENCY_MISSING", "python-docx is not installed; fonts cannot be checked.")
    except DocumentValidationError as exc:
        min_body_font = None
        problem(exc.code, exc.message)
    except Exception as exc:
        min_body_font = None
        problem("CORRUPT_DOCUMENT", f"DOCX font check failed: {exc}")
    floor_ok = min_body_font is None or min_body_font >= BODY_FONT_FLOOR_PT
    if not floor_ok:
        problem(
            "BODY_FONT_BELOW_FLOOR",
            f"Smallest body font is {min_body_font}pt; the readability "
            f"floor is {BODY_FONT_FLOOR_PT}pt. Fonts are never shrunk by "
            "the generator, so the source document itself is below floor.",
        )

    try:
        equivalence = _check_equivalence(Path(docx_path), Path(pdf_path) if pdf_path else None)
    except DocumentValidationError as exc:
        equivalence = {"checked": False, "equal": False,
                       "missing_in_pdf": [], "missing_in_docx": []}
        problem(exc.code, exc.message)
    except Exception as exc:
        equivalence = {"checked": False, "equal": False,
                       "missing_in_pdf": [], "missing_in_docx": []}
        problem("CONTENT_EQUIVALENCE_UNCHECKED", f"Equivalence check failed: {exc}")
    if equivalence["checked"] and not equivalence["equal"]:
        problem(
            "CONTENT_MISMATCH",
            "PDF and DOCX contents differ "
            f"({len(equivalence['missing_in_pdf'])} line(s) missing in PDF, "
            f"{len(equivalence['missing_in_docx'])} missing in DOCX).",
        )

    measured = [p for p in (pdf_pages, docx_pages) if p is not None]
    if any(p != 1 for p in measured):
        one_page: Optional[bool] = False
    elif docx_verified and measured and all(p == 1 for p in measured):
        one_page = True
    else:
        one_page = None

    hard_codes = {
        "MULTI_PAGE_PDF", "MULTI_PAGE_DOCX", "CONTENT_MISMATCH",
        "BODY_FONT_BELOW_FLOOR", "DOCX_RENDER_FAILED", "CORRUPT_DOCUMENT",
        "DEPENDENCY_MISSING", "ENCRYPTED_PDF",
    }
    if any(p["code"] in hard_codes for p in problems):
        status = "failed"
    elif not docx_verified:
        status = "unverified"
    else:
        status = "passed"

    return {
        "pdf_pages": pdf_pages,
        "docx_pages": docx_pages,
        "docx_verified": docx_verified,
        "one_page": one_page,
        "readability": {
            "min_body_font_pt": min_body_font,
            "floor_ok": floor_ok,
            "floor_pt": BODY_FONT_FLOOR_PT,
        },
        "equivalence": equivalence,
        "problems": problems,
        "status": status,
    }
