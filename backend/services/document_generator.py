"""One-page document generation orchestration (Task 08, Phase 6).

Turns a working DOCX copy + its internal parsed-resume dict into a
candidate DOCX + PDF pair under a caller-provided ``out_dir``, validates
them, and returns a GenerationOutcome-shaped dict per ARCHITECTURE.md
section 9.6.  The service/routes layer (Task 10) owns DB persistence of
``generation_attempts``/``generated_files`` rows, download-token issuance,
and stripping internal paths before any API response - this module only
writes files under ``out_dir`` with UUID names and returns metadata
(including internal ``path`` values in ``files[]`` and a ``metadata``
block, both explicitly for the persistence layer to handle).

Outcome semantics (section 9.6 locked outcomes):
* PDF exactly 1 page + DOCX verified exactly 1 page + equivalence +
  font floor  -> ``succeeded`` / ``passed``.
* Still >1 page after the deterministic optimisation loop ->
  ``needs_input`` / ``failed`` / ``required_user_action="shorten_content"``
  with ``overflow.longest_sections``.  Per ADR-004 / section 13.3 the
  shortening itself happens afterwards as a user-approved chat EditPlan
  plus regeneration - this generator NEVER rewrites or deletes content.
* DOCX page count unverifiable (no LibreOffice) with PDF == 1 page ->
  ``needs_input`` / ``unverified`` / ``accept_unverified`` unless the
  caller passes ``allow_unverified=True``, in which case ``succeeded`` /
  ``unverified`` with the ``PAGE_COUNT_UNVERIFIED`` warning retained.
* Hard failures (corrupt candidate, content-equivalence mismatch,
  renderer crash) raise :class:`GenerationError` - the service maps that
  to the section 9.6 ``500 DOCUMENT_GENERATION_FAILED`` envelope and
  audit-logs the attempt.  No ``succeeded`` outcome is ever returned for
  them.

Optimisation loop (bounded, deterministic, section 6.3 steps 1-2):
(1) tighten paragraph spacing (space_before -> 0, space_after -> 2pt,
line_spacing -> 1.0) then (2) reduce margins to the 0.4in floor,
re-rendering and re-validating after each step.  Fonts are never reduced
(the 9.5pt body floor is only *checked* by the validator) and no text is
added, removed, or rewritten.

Rendering: LibreOffice headless when found (the rendered PDF then also
verifies the DOCX page count).  Without it, the deliverable PDF is built
by the ReportLab fallback from the parsed sections' text and labelled
``metadata.fallback_pdf=true`` with warning ``PDF_RENDER_FALLBACK`` -
that PDF's pagination does not verify the DOCX, hence the unverified
gate above.  Inputs are never mutated: generation works on copies under
``out_dir`` (UUID-stemmed ``<uuid>.docx`` / ``<uuid>.pdf``).

PDF-source resumes go through :func:`generate_from_parsed_pdf`, which
reconstructs a DOCX via Task 07's ``build_reconstructed_docx``, then runs
the same generation path on a re-parseable copy, propagating the
reconstruction's approximate flag/warnings into the outcome.
"""

from __future__ import annotations

import logging
import shutil
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

try:  # package import (uvicorn backend.main:app)
    from ..document_engine import document_validator as validator
    from ..document_engine.layout_preserver import (
        MissingDependencyError,
        strip_bullet_prefix,
    )
    from ..document_engine.pdf_editor import build_reconstructed_docx
except ImportError:  # pragma: no cover - direct-module fallback
    from backend.document_engine import document_validator as validator  # type: ignore
    from backend.document_engine.layout_preserver import (  # type: ignore
        MissingDependencyError,
        strip_bullet_prefix,
    )
    from backend.document_engine.pdf_editor import build_reconstructed_docx  # type: ignore

logger = logging.getLogger(__name__)

__all__ = ["GenerationError", "generate", "generate_from_parsed_pdf"]

PathLike = Union[str, Path]

_MARGIN_FLOOR_INCHES = 0.4
_MEDIA_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


class GenerationError(ValueError):
    """Hard generation failure (corrupt input, renderer crash, ...).

    ``code`` defaults to ``DOCUMENT_GENERATION_FAILED`` (ARCH section 9.7,
    HTTP 500 mapping owned by the service/routes layer).
    """

    def __init__(
        self,
        message: str,
        code: str = "DOCUMENT_GENERATION_FAILED",
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.details: Dict[str, Any] = dict(details or {})


def _now_z() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _load_docx() -> Any:
    try:
        import docx

        return docx
    except ImportError as exc:
        raise MissingDependencyError(
            "python-docx is required for document generation but is not installed.",
            details={"package": "python-docx"},
        ) from exc


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------
def _longest_sections(parsed: Dict[str, Any], limit: int = 5) -> List[Dict[str, Any]]:
    """Top sections by word count (heading words excluded), for the
    section 9.6 ``overflow.longest_sections`` ask-user payload."""
    sections = parsed.get("sections") if isinstance(parsed, dict) else None
    if not isinstance(sections, list):
        return []
    ranked: List[Tuple[int, int, Dict[str, Any]]] = []
    for position, section in enumerate(sections):
        if not isinstance(section, dict):
            continue
        word_count = len(str(section.get("text") or "").split())
        if word_count == 0:
            continue
        ranked.append((position, word_count, {
            "section_type": section.get("section_type"),
            "heading": section.get("heading"),
            "word_count": word_count,
        }))
    ranked.sort(key=lambda item: (-item[1], item[0]))
    return [entry for _pos, _count, entry in ranked[:limit]]


def _iter_all_paragraphs(document: Any) -> List[Any]:
    paragraphs: List[Any] = list(document.paragraphs)
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                paragraphs.extend(cell.paragraphs)
    for section in document.sections:
        paragraphs.extend(section.header.paragraphs)
        paragraphs.extend(section.footer.paragraphs)
    return paragraphs


# ---------------------------------------------------------------------------
# Deterministic optimisation steps (spacing, then margins - never fonts,
# never content)
# ---------------------------------------------------------------------------
def _tighten_spacing(candidate_path: Path) -> bool:
    """Step 1: space_before->0pt, space_after->2pt, line_spacing->1.0 where
    currently looser.  Returns True when anything changed."""
    docx = _load_docx()
    from docx.shared import Pt

    try:
        document = docx.Document(str(candidate_path))
    except Exception as exc:
        raise GenerationError(
            "Candidate DOCX could not be opened for spacing optimisation; "
            "it may be corrupt.",
            details={"reason": str(exc)},
        ) from exc
    changed = False
    for paragraph in _iter_all_paragraphs(document):
        fmt = paragraph.paragraph_format
        if fmt.space_before is None or fmt.space_before.pt > 0:
            fmt.space_before = Pt(0)
            changed = True
        if fmt.space_after is None or fmt.space_after.pt > 2:
            fmt.space_after = Pt(2)
            changed = True
        spacing = fmt.line_spacing
        if spacing is None:
            fmt.line_spacing = 1.0
            changed = True
        elif isinstance(spacing, (int, float)) and not isinstance(spacing, bool) and spacing > 1.0:
            fmt.line_spacing = 1.0
            changed = True
    if changed:
        document.save(str(candidate_path))
    return changed


def _reduce_margins(candidate_path: Path) -> bool:
    """Step 2: reduce every section margin toward the 0.4in floor."""
    docx = _load_docx()
    from docx.shared import Inches

    try:
        document = docx.Document(str(candidate_path))
    except Exception as exc:
        raise GenerationError(
            "Candidate DOCX could not be opened for margin optimisation; "
            "it may be corrupt.",
            details={"reason": str(exc)},
        ) from exc
    changed = False
    for section in document.sections:
        for attr in ("top_margin", "bottom_margin", "left_margin", "right_margin"):
            current = getattr(section, attr, None)
            if current is not None and current.inches > _MARGIN_FLOOR_INCHES:
                setattr(section, attr, Inches(_MARGIN_FLOOR_INCHES))
                changed = True
    if changed:
        document.save(str(candidate_path))
    return changed


# ---------------------------------------------------------------------------
# PDF rendering (LibreOffice required)
# ---------------------------------------------------------------------------
def _render_docx_with_reportlab(candidate_docx: Path, pdf_out: Path) -> None:
    """Render a DOCX file to PDF using ReportLab as a fallback when LibreOffice is unavailable."""
    from xml.sax.saxutils import escape
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from reportlab.lib import colors

    doc = Document(str(candidate_docx))
    section = doc.sections[0] if doc.sections else None
    page_w = section.page_width.pt if section and section.page_width else letter[0]
    page_h = section.page_height.pt if section and section.page_height else letter[1]
    left_m = section.left_margin.pt if section and section.left_margin else 36.0
    right_m = section.right_margin.pt if section and section.right_margin else 36.0
    top_m = section.top_margin.pt if section and section.top_margin else 36.0
    bottom_m = section.bottom_margin.pt if section and section.bottom_margin else 36.0

    align_map = {
        WD_ALIGN_PARAGRAPH.LEFT: TA_LEFT,
        WD_ALIGN_PARAGRAPH.CENTER: TA_CENTER,
        WD_ALIGN_PARAGRAPH.RIGHT: TA_RIGHT,
        WD_ALIGN_PARAGRAPH.JUSTIFY: TA_JUSTIFY,
    }

    def _para_to_flowable(para: Any, idx: int) -> Any:
        parts: List[str] = []
        font_size = 10.0
        for run in para.runs:
            txt = escape(run.text or "")
            if not txt:
                continue
            if run.font.size is not None:
                font_size = float(run.font.size.pt)
            if run.bold:
                txt = f"<b>{txt}</b>"
            if run.italic:
                txt = f"<i>{txt}</i>"
            parts.append(txt)
        rich = "".join(parts)
        if not rich.strip() and (para.text or "").strip():
            rich = escape(para.text)
        if not rich.strip():
            return Spacer(1, max(2.0, font_size * 0.4))
        pf = para.paragraph_format
        space_before = pf.space_before.pt if pf.space_before else 0.0
        space_after = pf.space_after.pt if pf.space_after else 2.0
        alignment = align_map.get(para.alignment, TA_LEFT)
        style = ParagraphStyle(
            name=f"RLP_{idx}",
            fontName="Helvetica",
            fontSize=font_size,
            leading=max(font_size * 1.18, font_size + 2.0),
            alignment=alignment,
            spaceBefore=space_before,
            spaceAfter=space_after,
        )
        return Paragraph(rich, style)

    story: List[Any] = []
    para_map = {p._element: p for p in doc.paragraphs}
    tbl_map = {t._element: t for t in doc.tables}
    idx = 0
    if section and section.header:
        for hp in section.header.paragraphs:
            if (hp.text or "").strip():
                story.append(_para_to_flowable(hp, idx))
                idx += 1
    for child in doc.element.body:
        if child in para_map:
            story.append(_para_to_flowable(para_map[child], idx))
            idx += 1
        elif child in tbl_map:
            tbl = tbl_map[child]
            data: List[List[Any]] = []
            for row in tbl.rows:
                row_cells: List[Any] = []
                for cell in row.cells:
                    cell_flowables = [_para_to_flowable(p, idx + i) for i, p in enumerate(cell.paragraphs)]
                    idx += len(cell.paragraphs)
                    row_cells.append(cell_flowables if len(cell_flowables) > 1 else (cell_flowables[0] if cell_flowables else ""))
                data.append(row_cells)
            if data:
                t = Table(data)
                t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 2), ("RIGHTPADDING", (0, 0), (-1, -1), 2), ("TOPPADDING", (0, 0), (-1, -1), 1), ("BOTTOMPADDING", (0, 0), (-1, -1), 1)]))
                story.append(t)
    if section and section.footer:
        for fp in section.footer.paragraphs:
            if (fp.text or "").strip():
                story.append(_para_to_flowable(fp, idx))
                idx += 1

    if not story:
        story.append(Spacer(1, 12))

    pdf_out.parent.mkdir(parents=True, exist_ok=True)
    pdf_doc = SimpleDocTemplate(
        str(pdf_out),
        pagesize=(page_w, page_h),
        leftMargin=left_m,
        rightMargin=right_m,
        topMargin=top_m,
        bottomMargin=bottom_m,
    )
    pdf_doc.build(story)


def _render_candidate_pdf(
    candidate_docx: Path, pdf_out: Path
) -> Tuple[bool, List[Dict[str, str]]]:
    """Render the PDF from the exact final DOCX candidate using LibreOffice, or ReportLab fallback."""
    if validator.find_libreoffice() is None:
        try:
            _render_docx_with_reportlab(candidate_docx, pdf_out)
        except Exception as exc:
            raise GenerationError(
                f"ReportLab fallback failed to render the candidate DOCX: {exc}",
                code="DOCUMENT_GENERATION_FAILED",
            ) from exc
        return True, [
            {
                "code": "REPORTLAB_FALLBACK",
                "message": "LibreOffice is not installed; rendered PDF using ReportLab fallback.",
            }
        ]
    try:
        with tempfile.TemporaryDirectory(prefix="gen_render_") as tmp:
            rendered = validator.render_docx_to_pdf(candidate_docx, tmp)
            pdf_out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(rendered, pdf_out)
    except validator.DocumentValidationError as exc:
        raise GenerationError(
            f"LibreOffice failed to render the candidate DOCX: {exc.message}",
            code="DOCUMENT_GENERATION_FAILED",
            details={"reason": exc.details},
        ) from exc
    return False, []


# ---------------------------------------------------------------------------
# Outcome assembly
# ---------------------------------------------------------------------------
def _file_entry(
    file_id: str, fmt: str, path: Path, page_count: Optional[int], validation_status: str
) -> Dict[str, Any]:
    return {
        "id": file_id,
        "format": fmt,
        "media_type": _MEDIA_TYPES[fmt],
        "size_bytes": path.stat().st_size if path.is_file() else 0,
        "page_count": page_count,
        "validation_status": validation_status,
        # Internal storage path for the persistence layer (Task 10 must
        # strip this before any API response; section 9.1).
        "path": str(path),
        "download_url": None,
        "preview_url": None,
        "expires_at": None,
    }


def _is_overflow(validation: Dict[str, Any]) -> bool:
    return (validation.get("pdf_pages") or 0) > 1 or (validation.get("docx_pages") or 0) > 1


# ---------------------------------------------------------------------------
# Main entry points
# ---------------------------------------------------------------------------
def generate(
    working_docx_path: PathLike,
    parsed_internal: Dict[str, Any],
    out_dir: PathLike,
    *,
    allow_unverified: bool = False,
    project_id: Optional[str] = None,
    resume_version_id: Optional[str] = None,
    attempt_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Generate + validate a one-page DOCX/PDF pair from a working copy.

    ``working_docx_path`` is the caller's edited copy (never mutated);
    ``parsed_internal`` is the internal Task 03 dict for that same version
    (layout included - the ReportLab fallback and longest-section
    reporting read it); ``out_dir`` receives UUID-named outputs only.
    Returns the section 9.6 outcome dict (plus an internal ``metadata``
    block for persistence).  Raises :class:`GenerationError` for hard
    failures (corrupt candidate, equivalence mismatch, renderer crash).
    """
    source = Path(working_docx_path)
    if not source.is_file() or source.stat().st_size == 0:
        raise GenerationError(
            "Working DOCX for generation was not found or is empty.",
            code="CORRUPT_DOCUMENT",
            details={"path": str(source)},
        )
    if not isinstance(parsed_internal, dict) or not isinstance(
        parsed_internal.get("sections"), list
    ):
        raise GenerationError(
            "Generation requires the internal parsed-resume dict "
            "(sections + layout) for the version being generated.",
            code="INVALID_PARSED_RESUME",
        )
    destination = Path(out_dir)
    destination.mkdir(parents=True, exist_ok=True)

    stem = str(uuid.uuid4())
    candidate = destination / f"{stem}.docx"
    pdf_out = destination / f"{stem}.pdf"
    shutil.copy2(source, candidate)

    # Sanity: candidate must open cleanly before any rendering/optimising.
    docx_module = _load_docx()
    try:
        docx_module.Document(str(candidate))
    except Exception as exc:
        raise GenerationError(
            "Candidate DOCX could not be opened; it may be corrupt.",
            code="CORRUPT_DOCUMENT",
            details={"reason": str(exc)},
        ) from exc

    fallback_pdf, warnings = _render_candidate_pdf(candidate, pdf_out)
    validation = validator.validate_document(candidate, pdf_out)
    applied_optimisations: List[str] = []

    if _is_overflow(validation):
        if _tighten_spacing(candidate):
            applied_optimisations.append("tighten_spacing")
        fallback_pdf, render_warnings = _render_candidate_pdf(
            candidate, pdf_out
        )
        for warning in render_warnings:
            if warning not in warnings:
                warnings.append(warning)
        validation = validator.validate_document(candidate, pdf_out)
    if _is_overflow(validation):
        if _reduce_margins(candidate):
            applied_optimisations.append("reduce_margins_to_floor")
        fallback_pdf, render_warnings = _render_candidate_pdf(
            candidate, pdf_out
        )
        for warning in render_warnings:
            if warning not in warnings:
                warnings.append(warning)
        validation = validator.validate_document(candidate, pdf_out)

    equivalence = validation.get("equivalence") or {}
    if equivalence.get("checked") and not equivalence.get("equal"):
        # Hard gate (§9.6): mismatched artifacts are never reported as
        # success. The validator comparison is wrap/glyph-insensitive
        # (document_validator._check_equivalence), so reaching here means
        # words/numbers genuinely differ between candidate and fallback.
        # Line contents stay server-side in details/logs (counts only in
        # logs); the route maps this to a category-specific 500 envelope.
        logger.warning(
            "generation equivalence mismatch missing_in_pdf=%d missing_in_docx=%d",
            len(equivalence.get("missing_in_pdf") or []),
            len(equivalence.get("missing_in_docx") or []),
        )
        raise GenerationError(
            "Generated PDF and DOCX contents differ; refusing to report "
            "success for mismatched artifacts.",
            code="CONTENT_EQUIVALENCE_FAILED",
            details={
                "missing_in_pdf": equivalence.get("missing_in_pdf") or [],
                "missing_in_docx": equivalence.get("missing_in_docx") or [],
            },
        )

    docx_verified = bool(validation.get("docx_verified"))
    if not docx_verified:
        pdf_pages = validation.get("pdf_pages")
        pdf_page_status = (
            f"The generated PDF has {pdf_pages} page(s)."
            if pdf_pages is not None
            else "The generated PDF page count could not be verified."
        )
        warning = {
            "code": "PAGE_COUNT_UNVERIFIED",
            "message": (
                "DOCX page count is unverified (LibreOffice rendering "
                f"unavailable). {pdf_page_status} The DOCX could paginate "
                "differently in Word."
            ),
        }
        if warning not in warnings:
            warnings.append(warning)

    files = [
        _file_entry(
            str(uuid.uuid4()), "docx", candidate,
            validation.get("docx_pages"),
            "passed" if docx_verified and validation.get("docx_pages") == 1 else "unverified",
        ),
        _file_entry(
            str(uuid.uuid4()), "pdf", pdf_out,
            validation.get("pdf_pages"),
            "passed" if validation.get("pdf_pages") == 1 else "unverified",
        ),
    ]

    overflow_payload: Optional[Dict[str, Any]] = None
    if _is_overflow(validation):
        longest = _longest_sections(parsed_internal)
        overflow_payload = {
            "message": (
                "The generated resume still exceeds one page after spacing "
                "and margin optimisation. Shorten the longest sections via "
                "chat, apply the proposed edit, then regenerate."
            ),
            "longest_sections": longest,
        }

    floor_ok = bool((validation.get("readability") or {}).get("floor_ok", True))
    if not floor_ok:
        status = "needs_input"
        validation_status = "failed"
        # Preserve an actionable next step when overflow is also present.
        # The source typography warning remains visible so shortening is not
        # presented as a fix for an unreadably small original font.
        required_user_action: Optional[str] = (
            "shorten_content" if _is_overflow(validation) else None
        )
        warnings.append({
            "code": "BODY_FONT_BELOW_FLOOR",
            "message": (
                "The source document's body text is below the 9.5pt "
                "readability floor; generation never shrinks fonts. Replace "
                "or correct the source document's typography before using "
                "the generated resume."
            ),
        })
    elif _is_overflow(validation):
        status = "needs_input"
        validation_status = "failed"
        required_user_action = "shorten_content"
    elif not docx_verified:
        validation_status = "unverified"
        if allow_unverified or fallback_pdf:
            status = "succeeded"
            required_user_action = None
        else:
            status = "needs_input"
            required_user_action = "accept_unverified"
    else:
        status = "succeeded"
        validation_status = "passed"
        required_user_action = None

    return {
        "id": attempt_id or str(uuid.uuid4()),
        "project_id": project_id,
        "resume_version_id": resume_version_id,
        "status": status,
        "validation_status": validation_status,
        "required_user_action": required_user_action,
        "files": files,
        "overflow": overflow_payload,
        "warnings": warnings,
        "created_at": _now_z(),
        "metadata": {
            "fallback_pdf": bool(fallback_pdf),
            "libreoffice_found": validator.find_libreoffice() is not None,
            "applied_optimisations": applied_optimisations,
            "validation": validation,
            "allow_unverified": bool(allow_unverified),
        },
    }


def generate_from_parsed_pdf(
    parsed_internal: Dict[str, Any],
    source_pdf_path: PathLike,
    out_dir: PathLike,
    **kwargs: Any,
) -> Dict[str, Any]:
    """PDF-source flow: reconstruct a DOCX (Task 07), then generate.

    ``kwargs`` are forwarded to :func:`generate` (``allow_unverified``,
    ``project_id``, ``resume_version_id``, ``attempt_id``).  The
    reconstruction result is propagated: its warnings are merged into the
    outcome and ``metadata.source_reconstruction`` records fidelity
    metadata (including ``approximate``).  The reconstructed intermediate
    DOCX lives in a private temp directory and is not left in ``out_dir``.
    """
    source = Path(source_pdf_path)
    if not source.is_file():
        raise GenerationError(
            "Source PDF for reconstruction was not found.",
            code="CORRUPT_DOCUMENT",
            details={"path": str(source)},
        )
    if not isinstance(parsed_internal, dict):
        raise GenerationError(
            "Generation from PDF requires the internal parsed-resume dict.",
            code="INVALID_PARSED_RESUME",
        )
    if parsed_internal.get("source_format") not in (None, "pdf"):
        raise GenerationError(
            "generate_from_parsed_pdf requires a PDF-source parsed resume; "
            "use generate() with the working DOCX instead.",
            code="INVALID_PARSED_RESUME",
            details={"source_format": parsed_internal.get("source_format")},
        )
    with tempfile.TemporaryDirectory(prefix="pdf_reconstruct_") as tmp:
        reconstructed = Path(tmp) / "reconstructed.docx"
        rec_result = build_reconstructed_docx(parsed_internal, reconstructed)
        outcome = generate(reconstructed, parsed_internal, out_dir, **kwargs)
    warnings = list(outcome.get("warnings") or [])
    for warning in rec_result.get("warnings") or []:
        if warning not in warnings:
            warnings.append(warning)
    outcome["warnings"] = warnings
    outcome.setdefault("metadata", {})["source_reconstruction"] = {
        "approximate": bool(rec_result.get("approximate")),
        "metadata": rec_result.get("metadata") or {},
    }
    outcome["metadata"]["approximate_source"] = bool(rec_result.get("approximate"))
    return outcome
