"""Run-preserving DOCX editing from approved EditPlans (Task 07, Phase 5).

Edits a WORKING COPY of the original DOCX in place with python-docx; the
uploaded original under ``storage/uploads/`` is never opened for writing.
Callers (service layer / Task 10 apply endpoint) are responsible for giving
this editor a per-project copy path (see :meth:`DocxEditor.from_copy`),
and for creating the new ``ResumeVersion`` afterwards by re-parsing the
saved copy - this editor deliberately does not invent new layout indices.

Consumed EditPlan contract (ARCHITECTURE.md sections 5.4/9.5, frozen):
each edit is a dict ``{edit_id?, section_id?, section_type?, section?,
action, new_text, rationale?, facts_used?}`` where ``action`` is one of
``replace | append | reorder_emphasis``.  The brief's ``emphasize`` spelling
(and ``emphasise``) is accepted as an alias for ``reorder_emphasis``; the
section is resolved by ``section_id`` first (the stable target of section
9.4), then by a ``section`` key holding either an id or a type, then by
``section_type`` (which must match exactly one section - ambiguity is a
per-item failure, never a guess).  ``apply_edit_plan`` also accepts a whole
proposal dict ``{"edits": [...]}`` or a single edit dict.

Per-item results: ``apply_edit_plan`` returns
``{"results": [{edit_id, section_id, section_type, section, action,
applied, code, reason}, ...], "applied_edit_ids": [...],
"skipped_edit_ids": [...], "applied_count": int, "skipped_count": int}``.
One item failing (stale text, unknown action/section, text-box limitation)
never aborts the batch - remaining items still run, per the brief.  The
service layer maps ``applied``/not-applied to the section 9.5 response's
``applied_edit_ids``/``skipped_edit_ids``.

Editing semantics:
* ``replace`` - non-empty lines of ``new_text`` are written into the
  section's existing content paragraphs in order (first line into the first
  paragraph via :func:`_write_paragraph_text`: first run takes the text,
  other runs are cleared, run styles untouched - ``paragraph.text =`` is
  never used).  Extra lines clone the last paragraph's XML.  Surplus body
  paragraphs are removed; surplus table/header/footer paragraphs are
  cleared but left in place (removal there risks part structure).
* ``append`` - each new line is a cloned paragraph (deep-copied ``w:p``
  XML, so style/numbering/bullet formatting travel with it) inserted after
  the section's last content paragraph, inside the same cell/part for
  table/header/footer sections.  A leading bullet glyph in ``new_text`` is
  stripped when the template paragraph already carries list numbering, so
  bullets never double up.
* ``reorder_emphasis`` - paragraphs whose text matches phrases in
  ``new_text`` are moved to the front of their section content (in
  ``new_text`` order).  If they are already there, or none match, the item
  is ``applied=False`` with an explicit reason - nothing is fabricated.

Safety: before writing, each target paragraph's current text is loosely
matched (:func:`_loose_match`) against the text Task 03 captured in the
parsed-resume layout for that exact location.  Resolution tolerates index
drift caused by this batch's own earlier inserts (preferred index first,
then a unique text match in the same pool) but a genuine mismatch raises
:class:`EditApplicationError` for that item only (code ``stale_text``) -
the editor never writes into a paragraph it cannot recognise.  Sections
whose content lives in text boxes are reported with code
``TEXT_BOX_CONTENT_NOT_EDITABLE``, never silently skipped.

PDF-source resumes: this editor edits DOCX files.  For PDF input the flow
is reconstruct (``pdf_editor.build_reconstructed_docx``) -> re-parse the
reconstructed DOCX with Task 03 -> edit with that fresh layout; edits
handed a PDF parsed-resume fail per-item with ``unsupported_source_format``.

Post-edit page counting / one-page validation is Task 08's job; nothing
here claims a page count.
"""

from __future__ import annotations

import copy
import shutil
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple, Union

try:  # package import (uvicorn backend.main:app)
    from .layout_preserver import (
        CorruptDocumentError,
        MissingDependencyError,
        strip_bullet_prefix,
    )
except ImportError:  # pragma: no cover - direct-module fallback
    from backend.document_engine.layout_preserver import (  # type: ignore
        CorruptDocumentError,
        MissingDependencyError,
        strip_bullet_prefix,
    )

__all__ = [
    "DocxEditor",
    "EditApplicationError",
    "normalize_action",
    "resolve_section",
    "coerce_edits",
]

PathLike = Union[str, Path]

_ACTION_ALIASES: Dict[str, str] = {
    "replace": "replace",
    "append": "append",
    "add": "append",
    "reorder_emphasis": "reorder_emphasis",
    "reorder": "reorder_emphasis",
    "emphasize": "reorder_emphasis",
    "emphasise": "reorder_emphasis",
    "emphasis": "reorder_emphasis",
}


class EditApplicationError(ValueError):
    """One edit could not be applied (stale text, bad target, ...) .

    ``code`` is machine-readable for per-item results; the message is
    human-readable and safe to surface to the service layer.
    """

    def __init__(
        self,
        message: str,
        code: str = "EDIT_APPLICATION_FAILED",
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.details: Dict[str, Any] = dict(details or {})


# ---------------------------------------------------------------------------
# Pure helpers (no python-docx needed - unit-testable with fake doubles)
# ---------------------------------------------------------------------------
def normalize_action(raw: Any) -> Optional[str]:
    """Normalise an EditPlan action, accepting the brief's ``emphasize``."""
    if not isinstance(raw, str):
        return None
    return _ACTION_ALIASES.get(raw.strip().lower().replace(" ", "_").replace("-", "_"))


def coerce_edits(edits: Any) -> List[Any]:
    """Accept a list of edits, a proposal dict ``{"edits": [...]}``, or one edit."""
    if isinstance(edits, dict):
        inner = edits.get("edits")
        if isinstance(inner, list):
            return list(inner)
        return [edits]
    if isinstance(edits, (list, tuple)):
        return list(edits)
    raise EditApplicationError(
        "EditPlan must be a list of edit dicts or a proposal dict with an "
        "'edits' list.",
        code="invalid_edit_plan",
    )


def resolve_section(
    edit: Dict[str, Any], sections: Sequence[Dict[str, Any]]
) -> Tuple[Optional[Dict[str, Any]], str, str]:
    """Resolve an edit to a parsed-resume section.

    Returns ``(section_or_None, code, reason)``.  ``section_id`` wins;
    a legacy ``section`` key may hold an id or a type; ``section_type``
    must identify exactly one section.
    """
    by_id = {
        str(s.get("section_id")): s
        for s in sections
        if isinstance(s, dict) and s.get("section_id")
    }
    section_id = edit.get("section_id")
    legacy_section = edit.get("section")
    if isinstance(section_id, str) and section_id.strip():
        found = by_id.get(section_id.strip())
        if found is not None:
            return found, "OK", "resolved by section_id"
        return None, "section_not_found", f"No section with id '{section_id}'."
    if isinstance(legacy_section, str) and legacy_section.strip() in by_id:
        return by_id[legacy_section.strip()], "OK", "resolved by section id"
    section_type = edit.get("section_type")
    if not (isinstance(section_type, str) and section_type.strip()):
        if isinstance(legacy_section, str) and legacy_section.strip():
            section_type = legacy_section.strip()
    if isinstance(section_type, str) and section_type.strip():
        wanted = section_type.strip()
        candidates = [
            s for s in sections
            if isinstance(s, dict) and s.get("section_type") == wanted
        ]
        if len(candidates) == 1:
            return candidates[0], "OK", "resolved by section_type"
        if len(candidates) > 1:
            ids = ", ".join(str(s.get("section_id")) for s in candidates)
            return None, "ambiguous_section_type", (
                f"section_type '{wanted}' matches multiple sections ({ids}); "
                "a section_id is required to choose one."
            )
        return None, "section_not_found", f"No section of type '{wanted}'."
    return None, "section_not_found", (
        "Edit carries no section_id/section_type/section to target."
    )


def _normalize_for_match(text: Any) -> str:
    if not isinstance(text, str):
        return ""
    clean, _, _ = strip_bullet_prefix(text.strip())
    return " ".join(clean.lower().split()).strip(" .,:;")


def _loose_match(expected: Any, actual: Any) -> bool:
    """Lenient equality for stale-text checks: normalised equality,
    substantial containment either way, or >=0.6 token Jaccard.

    Containment requires the shorter side to carry at least 2 tokens and
    at least 40% of the longer side's tokens - otherwise a one-word
    heading such as "Summary" would spuriously "match" the expected
    sentence "Old summary text here." and the drift search could write
    into the heading paragraph."""
    exp = _normalize_for_match(expected)
    act = _normalize_for_match(actual)
    if not exp or not act:
        return False
    if exp == act:
        return True
    exp_tokens, act_tokens = exp.split(), act.split()
    shorter, longer = sorted((exp, act), key=len)
    shorter_count = len(shorter.split())
    longer_count = len(longer.split())
    if (
        shorter_count >= 2
        and shorter_count >= 0.4 * longer_count
        and (exp in act or act in exp)
    ):
        return True
    exp_set, act_set = set(exp_tokens), set(act_tokens)
    union = exp_set | act_set
    if not union:
        return False
    return len(exp_set & act_set) / len(union) >= 0.6


def _split_new_lines(new_text: str) -> List[str]:
    return [
        line.strip()
        for line in new_text.splitlines()
        if line.strip()
    ]


def _emphasis_decision(
    current_lines: Sequence[str], new_text: str
) -> Tuple[List[int], bool]:
    """Which current lines the emphasis phrases match, and whether they are
    already at the front in the requested order."""
    wanted = _split_new_lines(new_text)
    matched: List[int] = []
    used: set = set()
    for phrase in wanted:
        for index, current in enumerate(current_lines):
            if index in used:
                continue
            if _loose_match(phrase, current):
                matched.append(index)
                used.add(index)
                break
    already = bool(matched) and matched == list(range(len(matched)))
    return matched, already


def _write_paragraph_text(paragraph: Any, new_text: str) -> str:
    """Run-preserving paragraph rewrite: first run gets the text, the rest
    are cleared.  Run objects/styles are never touched beyond ``.text``;
    ``paragraph.text =`` is never used (it destroys run formatting)."""
    runs = list(getattr(paragraph, "runs", None) or [])
    if runs:
        runs[0].text = new_text
        for run in runs[1:]:
            run.text = ""
        return new_text
    if str(getattr(paragraph, "text", "") or "").strip():
        # Text lives outside runs (e.g. a hyperlink element): appending a
        # run would duplicate it.  Fail loudly for this item instead.
        raise EditApplicationError(
            "Target paragraph text is not held in plain runs (hyperlink or "
            "field content) and cannot be replaced run-preservingly.",
            code="no_runs",
        )
    add_run = getattr(paragraph, "add_run", None)
    if callable(add_run):
        add_run(new_text)
        return new_text
    raise EditApplicationError(
        "Target paragraph has no runs and cannot accept text.",
        code="no_runs",
    )


def _paragraph_is_list(paragraph: Any) -> bool:
    """Best-effort list/numbering detection on a python-docx paragraph
    (or any object with ``style_name``/``_p`` attributes)."""
    style_name = getattr(paragraph, "style_name", None)
    if not isinstance(style_name, str):
        style_obj = getattr(paragraph, "style", None)
        style_name = getattr(style_obj, "name", None) if style_obj is not None else None
    if isinstance(style_name, str) and (
        "list" in style_name.lower() or "bullet" in style_name.lower()
    ):
        return True
    element = getattr(paragraph, "_p", None)
    if element is None:
        element = getattr(paragraph, "_element", None)
    try:
        if element is not None:
            p_pr = element.find(
                "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}pPr"
            )
            if p_pr is not None:
                return p_pr.find(
                    "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}numPr"
                ) is not None
    except Exception:
        return False
    return False


def _desired_line_text(raw_line: str, template_paragraph: Any) -> str:
    """strip a typed bullet glyph only when the template already renders
    real list numbering (avoids doubled bullets; keeps glyph-as-text for
    plain paragraphs)."""
    if _paragraph_is_list(template_paragraph):
        clean, is_bullet, _ = strip_bullet_prefix(raw_line)
        if is_bullet:
            return clean
    return raw_line.strip()


def _scan_text_boxes(path: Path) -> bool:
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


def _load_docx_module() -> Any:
    try:
        import docx

        return docx
    except ImportError as exc:
        raise MissingDependencyError(
            "python-docx is required to edit DOCX resumes but is not "
            "installed. Install it (see requirements.txt: python-docx) and "
            "retry.",
            details={"package": "python-docx"},
        ) from exc


# ---------------------------------------------------------------------------
# Expected-text maps from a Task 03 parsed-resume dict (pure)
# ---------------------------------------------------------------------------
def _build_expected_maps(parsed: Dict[str, Any]) -> Dict[str, Any]:
    """Index the layout's captured paragraph texts by location, for the
    stale-text safety check.  Tolerates stripped/partial layouts."""
    maps: Dict[str, Any] = {"body": {}, "cells": {}, "parts": {}}
    layout = parsed.get("layout") if isinstance(parsed, dict) else None
    docx_layout = layout.get("docx") if isinstance(layout, dict) else None
    if not isinstance(docx_layout, dict):
        return maps
    for para in docx_layout.get("paragraphs") or []:
        if isinstance(para, dict) and para.get("paragraph_index") is not None:
            maps["body"][int(para["paragraph_index"])] = para.get("text") or ""
    for table in docx_layout.get("tables") or []:
        if not isinstance(table, dict):
            continue
        for cell in table.get("cells") or []:
            if not isinstance(cell, dict):
                continue
            for para in cell.get("paragraphs") or []:
                if isinstance(para, dict) and para.get("paragraph_index") is not None:
                    key = (
                        int(cell.get("table_index", table.get("table_index", 0))),
                        int(cell.get("row", 0)),
                        int(cell.get("column", 0)),
                        int(para["paragraph_index"]),
                    )
                    maps["cells"][key] = para.get("text") or ""
    for part_name, extra_key in (("header", "headers"), ("footer", "footers")):
        for entry in docx_layout.get(extra_key) or []:
            if not isinstance(entry, dict):
                continue
            section_index = entry.get("section_index")
            for para in entry.get("paragraphs") or []:
                if isinstance(para, dict) and para.get("paragraph_index") is not None:
                    maps["parts"][(part_name, section_index, int(para["paragraph_index"]))] = (
                        para.get("text") or ""
                    )
    return maps


def _section_locations(section: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Ordered content locations for a section from its Task 03 layout.

    Order: headers, body paragraphs, table cells, footers.  (A section
    mixing body paragraphs and a table loses their interleaving - Task 03
    stored the groups separately; homogeneous sections are unaffected.)
    """
    layout = section.get("layout") if isinstance(section, dict) else None
    locations: List[Dict[str, Any]] = []
    if not isinstance(layout, dict) or layout.get("source_format") != "docx":
        return locations
    for ref in layout.get("header_refs") or []:
        locations.append({
            "kind": "header",
            "section_index": ref.get("section_index"),
            "paragraph_index": ref.get("paragraph_index"),
        })
    for index in layout.get("paragraph_indices") or []:
        locations.append({"kind": "body", "paragraph_index": index})
    for cell in layout.get("table_cells") or []:
        for p_index in cell.get("cell_paragraph_indices") or []:
            locations.append({
                "kind": "table",
                "table_index": cell.get("table_index"),
                "row": cell.get("row"),
                "column": cell.get("column"),
                "cell_paragraph_index": p_index,
            })
    for ref in layout.get("footer_refs") or []:
        locations.append({
            "kind": "footer",
            "section_index": ref.get("section_index"),
            "paragraph_index": ref.get("paragraph_index"),
        })
    return locations


# ---------------------------------------------------------------------------
# Editor
# ---------------------------------------------------------------------------
class DocxEditor:
    """Apply EditPlans to a working copy of a DOCX resume.

    ``DocxEditor(path, parsed_resume)`` opens ``path`` (which MUST be a
    working copy, never the uploaded original) and saves back to it by
    default.  ``save_path=`` redirects saves elsewhere and leaves ``path``
    read-only.  Use :meth:`from_copy` to copy an original to a working
    path in one step.  ``parsed_resume`` is the internal Task 03 dict
    (including layout) for the version being edited; it can also be
    supplied per-call to :meth:`apply_edit_plan`.
    """

    def __init__(
        self,
        path: PathLike,
        parsed_resume: Optional[Dict[str, Any]] = None,
        *,
        save_path: Optional[PathLike] = None,
    ) -> None:
        self._source_path = Path(path)
        self._save_path = Path(save_path) if save_path is not None else self._source_path
        self._docx_module = _load_docx_module()
        try:
            self._document = self._docx_module.Document(str(self._source_path))
        except Exception as exc:
            raise CorruptDocumentError(
                "This DOCX file could not be opened for editing. It may be "
                "corrupt or not a real .docx document.",
                details={"reason": str(exc)},
            ) from exc
        self._has_text_boxes = _scan_text_boxes(self._source_path)
        self._parsed_resume: Optional[Dict[str, Any]] = None
        self._sections: List[Dict[str, Any]] = []
        self._expected: Dict[str, Any] = {"body": {}, "cells": {}, "parts": {}}
        self._parsed_source_format: Optional[str] = None
        self._parsed_warnings: List[Dict[str, Any]] = []
        if parsed_resume is not None:
            self.set_parsed_resume(parsed_resume)

    @classmethod
    def from_copy(
        cls,
        original_path: PathLike,
        working_path: PathLike,
        parsed_resume: Optional[Dict[str, Any]] = None,
    ) -> "DocxEditor":
        """Copy ``original_path`` to ``working_path`` and edit the copy.

        The original is only read (byte-copied); all writes go to the
        working copy.  Parent directories of the working path are created.
        """
        source = Path(original_path)
        target = Path(working_path)
        if source.resolve() == target.resolve():
            raise EditApplicationError(
                "Working copy path must differ from the original path - "
                "originals are immutable.",
                code="same_path",
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        return cls(target, parsed_resume, save_path=target)

    # -- context ---------------------------------------------------------
    def set_parsed_resume(self, parsed_resume: Dict[str, Any]) -> None:
        if not isinstance(parsed_resume, dict):
            raise EditApplicationError(
                "Parsed resume must be the internal Task 03 dict "
                "(including layout metadata).",
                code="invalid_parsed_resume",
            )
        self._parsed_resume = parsed_resume
        sections = parsed_resume.get("sections")
        self._sections = [s for s in sections if isinstance(s, dict)] if isinstance(sections, list) else []
        self._expected = _build_expected_maps(parsed_resume)
        self._parsed_source_format = parsed_resume.get("source_format")
        warnings = parsed_resume.get("warnings")
        self._parsed_warnings = [w for w in warnings if isinstance(w, dict)] if isinstance(warnings, list) else []
        layout = parsed_resume.get("layout") if isinstance(parsed_resume.get("layout"), dict) else {}
        if layout.get("has_text_boxes"):
            self._has_text_boxes = True

    @property
    def document(self) -> Any:
        """The underlying python-docx document (for service-layer reads)."""
        return self._document

    @property
    def source_path(self) -> Path:
        return self._source_path

    @property
    def save_path(self) -> Path:
        return self._save_path

    def save(self, path: Optional[PathLike] = None) -> str:
        """Save to ``path`` or the constructor's save target.  Never writes
        to a distinct source path given alongside ``save_path``."""
        target = Path(path) if path is not None else self._save_path
        if target.resolve() == self._source_path.resolve() and self._save_path.resolve() != self._source_path.resolve():
            raise EditApplicationError(
                "Refusing to overwrite the source file; save to the "
                "working copy path instead.",
                code="same_path",
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        self._document.save(str(target))
        return str(target)

    def __enter__(self) -> "DocxEditor":
        return self

    def __exit__(self, *exc: Any) -> None:
        # No implicit save: callers save explicitly after reviewing results.
        return None

    # -- paragraph pools (real python-docx; overridable in tests) --------
    def _body_paragraphs(self) -> List[Any]:
        return list(self._document.paragraphs)

    def _table_cell_paragraphs(self, table_index: Any, row: Any, column: Any) -> List[Any]:
        try:
            return list(
                self._document.tables[int(table_index)].rows[int(row)].cells[int(column)].paragraphs
            )
        except (IndexError, TypeError, ValueError, KeyError):
            return []

    def _all_table_paragraphs(self, table_index: Any) -> List[Any]:
        try:
            table = self._document.tables[int(table_index)]
        except (IndexError, TypeError, ValueError, KeyError):
            return []
        paras: List[Any] = []
        for row in table.rows:
            for cell in row.cells:
                paras.extend(cell.paragraphs)
        return paras

    def _part_paragraphs(self, part: str, section_index: Any) -> List[Any]:
        try:
            section = self._document.sections[int(section_index)]
        except (IndexError, TypeError, ValueError, KeyError):
            return []
        part_obj = section.header if part == "header" else section.footer
        return list(part_obj.paragraphs)

    # -- paragraph primitives (real lxml; overridable in tests) ---------- 
    def _element_of(self, paragraph: Any) -> Any:
        element = getattr(paragraph, "_p", None)
        if element is None:
            element = getattr(paragraph, "_element", None)
        return element

    def _wrap_paragraph(self, element: Any, template: Any) -> Any:
        paragraph_cls = self._docx_module.text.paragraph.Paragraph
        parent = getattr(template, "_parent", None)
        if parent is None:
            parent = self._document
        return paragraph_cls(element, parent)

    def _clone_after(self, template: Any, after: Any) -> Any:
        """Deep-copy ``template``'s ``w:p`` XML and insert it after ``after``."""
        element = self._element_of(template)
        after_element = self._element_of(after)
        if after_element is None:
            after_element = element
        if element is None or after_element is None:
            raise EditApplicationError(
                "Cannot clone this paragraph (no XML element available).",
                code="clone_unsupported",
            )
        new_element = copy.deepcopy(element)
        after_element.addnext(new_element)
        return self._wrap_paragraph(new_element, template)

    def _remove_paragraph(self, paragraph: Any) -> None:
        element = self._element_of(paragraph)
        if element is None:
            return
        parent = element.getparent()
        if parent is not None:
            parent.remove(element)

    def _move_before(self, paragraph: Any, anchor: Any) -> None:
        element = self._element_of(paragraph)
        anchor_element = self._element_of(anchor)
        if element is None or anchor_element is None:
            raise EditApplicationError(
                "Cannot reorder this paragraph (no XML element available).",
                code="reorder_unsupported",
            )
        parent = element.getparent()
        if parent is not None and parent is anchor_element.getparent():
            parent.remove(element)
            anchor_element.addprevious(element)

    def _move_to_end(self, paragraph: Any) -> None:
        element = self._element_of(paragraph)
        if element is None:
            raise EditApplicationError(
                "Cannot reorder this paragraph (no XML element available).",
                code="reorder_unsupported",
            )
        parent = element.getparent()
        if parent is not None:
            parent.remove(element)
            parent.append(element)

    # -- location resolution + validation ---------------------------------
    def _expected_for(self, location: Dict[str, Any], fallback: Optional[str]) -> Optional[str]:
        kind = location.get("kind")
        if kind == "body":
            text = self._expected["body"].get(location.get("paragraph_index"))
        elif kind == "table":
            key = (
                location.get("table_index"),
                location.get("row"),
                location.get("column"),
                location.get("cell_paragraph_index"),
            )
            text = self._expected["cells"].get(key)
        elif kind in ("header", "footer"):
            key = (kind, location.get("section_index"), location.get("paragraph_index"))
            text = self._expected["parts"].get(key)
        else:
            text = None
        if text:
            return str(text)
        return fallback

    def _pool_for(self, location: Dict[str, Any]) -> List[Any]:
        kind = location.get("kind")
        if kind == "body":
            return self._body_paragraphs()
        if kind == "table":
            preferred = self._table_cell_paragraphs(
                location.get("table_index"), location.get("row"), location.get("column")
            )
            if preferred:
                return preferred
            return self._all_table_paragraphs(location.get("table_index"))
        if kind in ("header", "footer"):
            return self._part_paragraphs(kind, location.get("section_index"))
        return []

    def _preferred_paragraph(self, location: Dict[str, Any]) -> Optional[Any]:
        kind = location.get("kind")
        pool = self._pool_for(location)
        try:
            if kind == "body":
                index = int(location["paragraph_index"])
            elif kind == "table":
                index = int(location["cell_paragraph_index"])
            else:
                index = int(location["paragraph_index"])
        except (KeyError, TypeError, ValueError):
            return None
        return pool[index] if 0 <= index < len(pool) else None

    def _resolve_targets(
        self, section: Dict[str, Any]
    ) -> List[Dict[str, Any]]:
        """Resolve section locations to live paragraphs.

        Raises :class:`EditApplicationError` (``stale_text`` /
        ``location_not_found``) when a target cannot be recognised - the
        caller converts that to a per-item failure without writing.
        """
        if self._parsed_source_format not in (None, "docx"):
            raise EditApplicationError(
                "This parsed resume came from a PDF; DocxEditor edits DOCX "
                "files. Reconstruct to DOCX, re-parse it, then edit with "
                "that layout.",
                code="unsupported_source_format",
            )
        locations = _section_locations(section)
        if not locations:
            raise EditApplicationError(
                "Section has no editable paragraph locations in the parsed "
                "layout (layout metadata missing or section is empty); "
                "refusing to guess a target.",
                code="location_not_found",
                details={"section_id": section.get("section_id")},
            )
        section_lines = [
            line.strip()
            for line in str(section.get("text") or "").splitlines()
            if line.strip()
        ]
        resolved: List[Dict[str, Any]] = []
        used: set = set()
        for position, location in enumerate(locations):
            fallback = section_lines[position] if position < len(section_lines) else None
            expected = self._expected_for(location, fallback)
            preferred = self._preferred_paragraph(location)
            chosen: Optional[Any] = None
            drift_corrected = False
            if preferred is not None and id(preferred) not in used:
                if expected is None or _loose_match(expected, getattr(preferred, "text", "")):
                    chosen = preferred
            if chosen is None and expected:
                for candidate in self._pool_for(location):
                    if id(candidate) in used:
                        continue
                    if _loose_match(expected, getattr(candidate, "text", "")):
                        chosen = candidate
                        drift_corrected = True
                        break
            if chosen is None:
                raise EditApplicationError(
                    "Section text no longer matches the parsed layout at "
                    f"paragraph index {location.get('paragraph_index')!r} "
                    f"({location.get('kind')}); the document appears to "
                    "have changed since parsing. Re-parse and retry.",
                    code="stale_text",
                    details={
                        "section_id": section.get("section_id"),
                        "location": location,
                        "expected": (expected or "")[:120],
                    },
                )
            used.add(id(chosen))
            resolved.append({
                "location": location,
                "paragraph": chosen,
                "expected": expected,
                "drift_corrected": drift_corrected,
            })
        return resolved

    # -- actions ------------------------------------------------------------
    def _do_replace(
        self, section: Dict[str, Any], resolved: List[Dict[str, Any]], new_text: str
    ) -> None:
        lines = _split_new_lines(new_text)
        if not lines:
            raise EditApplicationError(
                "replace requires non-empty new_text.", code="invalid_edit"
            )
        paragraphs = [entry["paragraph"] for entry in resolved]
        original_count = len(paragraphs)
        last_written = paragraphs[0]
        for position, line in enumerate(lines):
            if position < original_count:
                target = paragraphs[position]
                _write_paragraph_text(
                    target, _desired_line_text(line, target)
                )
                last_written = target
            else:
                template = paragraphs[-1]
                clone = self._clone_after(template, last_written)
                _write_paragraph_text(
                    clone, _desired_line_text(line, template)
                )
                paragraphs.append(clone)
                last_written = clone
        # Surplus original paragraphs: clear, and remove body ones so no
        # empty bullet/blank lines remain.  Table/header/footer paragraphs
        # are cleared in place (part structure stays intact).
        for entry in resolved[len(lines):]:
            paragraph = entry["paragraph"]
            _write_paragraph_text(paragraph, "")
            if entry["location"].get("kind") == "body":
                self._remove_paragraph(paragraph)

    def _do_append(
        self, section: Dict[str, Any], resolved: List[Dict[str, Any]], new_text: str
    ) -> None:
        lines = _split_new_lines(new_text)
        if not lines:
            raise EditApplicationError(
                "append requires non-empty new_text.", code="invalid_edit"
            )
        template = resolved[-1]["paragraph"]
        after = template
        for line in lines:
            clone = self._clone_after(template, after)
            _write_paragraph_text(clone, _desired_line_text(line, template))
            after = clone

    def _do_emphasize(
        self,
        section: Dict[str, Any],
        resolved: List[Dict[str, Any]],
        new_text: str,
    ) -> Tuple[bool, str, str]:
        paragraphs = [entry["paragraph"] for entry in resolved]
        current_lines = [str(getattr(p, "text", "") or "") for p in paragraphs]
        matched, already = _emphasis_decision(current_lines, new_text)
        if not matched:
            return False, "emphasis_targets_not_found", (
                "None of the emphasis phrases were found in the section; "
                "nothing was moved (emphasis never fabricates content)."
            )
        if already:
            return False, "already_emphasized", (
                "The emphasised content is already at the start of the "
                "section in the requested order; no change was needed."
            )
        matched_set = set(matched)
        desired = [paragraphs[index] for index in matched]
        # Group by container (body / cell / part) so moves stay within the
        # same parent element.
        groups: Dict[Tuple[Any, ...], List[int]] = {}
        for index, entry in enumerate(resolved):
            loc = entry["location"]
            if loc.get("kind") == "table":
                key = ("table", loc.get("table_index"), loc.get("row"), loc.get("column"))
            elif loc.get("kind") in ("header", "footer"):
                key = (loc.get("kind"), loc.get("section_index"))
            else:
                key = ("body",)
            groups.setdefault(key, []).append(index)
        for indices in groups.values():
            group_matched = [i for i in matched if i in indices]
            if not group_matched:
                continue
            group_desired = [paragraphs[i] for i in group_matched]
            anchor = next(
                (paragraphs[i] for i in indices if i not in matched_set), None
            )
            for paragraph in group_desired:
                if anchor is not None:
                    self._move_before(paragraph, anchor)
                else:
                    self._move_to_end(paragraph)
        return True, "OK", (
            f"Moved {len(desired)} emphasised paragraph(s) to the front "
            "of the section."
        )

    # -- batch application ---------------------------------------------------
    def _result_entry(
        self,
        edit: Any,
        action: Optional[str],
        section: Optional[Dict[str, Any]],
        applied: bool,
        code: str,
        reason: str,
    ) -> Dict[str, Any]:
        edit_dict = edit if isinstance(edit, dict) else {}
        return {
            "edit_id": edit_dict.get("edit_id"),
            "section_id": (
                (section or {}).get("section_id") or edit_dict.get("section_id")
            ),
            "section_type": (
                (section or {}).get("section_type") or edit_dict.get("section_type")
            ),
            "section": edit_dict.get("section"),
            "action": action or edit_dict.get("action"),
            "applied": bool(applied),
            "code": code,
            "reason": reason,
        }

    def _textbox_likely(self) -> bool:
        if self._has_text_boxes:
            return True
        if any(
            w.get("code") == "TEXT_BOX_CONTENT_NOT_EDITABLE"
            for w in self._parsed_warnings
        ):
            return True
        return False

    def _apply_one(self, edit: Any) -> Dict[str, Any]:
        if not isinstance(edit, dict):
            return self._result_entry(
                edit, None, None, False, "invalid_edit",
                "Edit item is not an object; skipped.",
            )
        action = normalize_action(edit.get("action"))
        if action is None:
            return self._result_entry(
                edit, None, None, False, "invalid_action",
                f"Unknown action {edit.get('action')!r}; expected "
                "replace | append | reorder_emphasis.",
            )
        new_text = edit.get("new_text")
        if not isinstance(new_text, str) or not new_text.strip():
            return self._result_entry(
                edit, action, None, False, "invalid_edit",
                "Edit requires non-empty new_text.",
            )
        if self._parsed_resume is None:
            return self._result_entry(
                edit, action, None, False, "no_parsed_context",
                "No parsed resume is attached to this editor; pass the "
                "internal parsed-resume dict (with layout) first.",
            )
        section, code, reason = resolve_section(edit, self._sections)
        if section is None:
            if code == "section_not_found" and self._textbox_likely():
                return self._result_entry(
                    edit, action, None, False,
                    "TEXT_BOX_CONTENT_NOT_EDITABLE",
                    "This document contains text-box/shape content that "
                    "python-docx cannot reach or edit; the targeted "
                    "content could not be located and was not changed.",
                )
            return self._result_entry(edit, action, None, False, code, reason)
        try:
            resolved = self._resolve_targets(section)
            if action == "replace":
                self._do_replace(section, resolved, new_text)
                return self._result_entry(
                    edit, action, section, True, "OK",
                    "Section replaced in place (run styles preserved).",
                )
            if action == "append":
                self._do_append(section, resolved, new_text)
                return self._result_entry(
                    edit, action, section, True, "OK",
                    "Appended by cloning existing paragraph formatting.",
                )
            applied, emph_code, emph_reason = self._do_emphasize(
                section, resolved, new_text
            )
            return self._result_entry(
                edit, action, section, applied, emph_code, emph_reason
            )
        except EditApplicationError as exc:
            return self._result_entry(
                edit, action, section, False, exc.code, exc.message
            )

    def apply_edit_plan(
        self,
        edits: Any,
        parsed_resume: Optional[Dict[str, Any]] = None,
        *,
        continue_on_error: bool = True,
    ) -> Dict[str, Any]:
        """Apply a list of EditPlan edits, collecting per-item results.

        ``edits`` may be a list of edit dicts, a proposal dict with an
        ``edits`` list, or a single edit dict.  With
        ``continue_on_error=True`` (default) a failing item is reported
        and later items still run; no partial write occurs for the
        failing item itself (validation happens before any write, and a
        failure mid-write of that item stops that item - earlier items
        in the batch are already applied and are reported as such).
        """
        if parsed_resume is not None:
            self.set_parsed_resume(parsed_resume)
        items = coerce_edits(edits)
        results: List[Dict[str, Any]] = []
        for item in items:
            try:
                entry = self._apply_one(item)
            except EditApplicationError as exc:
                entry = self._result_entry(
                    item, normalize_action(
                        item.get("action") if isinstance(item, dict) else None
                    ),
                    None, False, exc.code, exc.message,
                )
            except Exception as exc:  # never crash the whole batch
                entry = self._result_entry(
                    item, normalize_action(
                        item.get("action") if isinstance(item, dict) else None
                    ),
                    None, False, "internal_error",
                    f"{type(exc).__name__}: {exc}",
                )
                if not continue_on_error:
                    results.append(entry)
                    break
                results.append(entry)
                continue
            results.append(entry)
            if not continue_on_error and not entry["applied"]:
                break
        applied_ids = [
            r["edit_id"] for r in results if r["applied"] and r.get("edit_id")
        ]
        skipped_ids = [
            r["edit_id"] for r in results if not r["applied"] and r.get("edit_id")
        ]
        return {
            "results": results,
            "applied_edit_ids": applied_ids,
            "skipped_edit_ids": skipped_ids,
            "applied_count": sum(1 for r in results if r["applied"]),
            "skipped_count": sum(1 for r in results if not r["applied"]),
        }
