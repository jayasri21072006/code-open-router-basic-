"""Deterministic resume <-> JD matching (Tasks 05, Milestone 2/3 Track B).

Pure standard library only; no network, no API key, no Gemini call.  This
module computes the ARCHITECTURE.md §5.3 ``AnalysisReport`` core.  Gemini
enrichment (Task 06) may later *word* suggestions, but it must never compute
the score or add/remove matched skills: this deterministic function remains
the sole authority for skill sets and arithmetic (ARCHITECTURE.md §4,
resume-intelligence skill: "Scoring with the LLM" is a listed mistake).

Output shape (plain ``dict``)::

    {
        "compatibility_score": float,                  # 0..100, transparent heuristic
        "score_breakdown": [                           # ARCH §9.4 component shape;
            {"component": "required_skills",           # points sum to the headline
             "points": float, "max_points": float, "explanation": str},
            ... preferred_skills | keywords | experience_signal ...
        ],
        "matched_skills": [                            # required first, then preferred
            {"skill": str, "requirement": "required"|"preferred",
             "sections": [str, ...],                   # resume-section citations
             "evidence": [str, ...]},                  # verbatim snippets / claimed items
            ...
        ],
        "missing_skills": [                            # required first
            {"skill": str, "requirement": "required"|"preferred"}, ...
        ],
        "relevant_projects": [str, ...],               # ARCH §9.4: project names
        "suggestions": [                               # ARCH §9.4 shape
            {"category": str, "message": str, "related_skills": [str, ...]}, ...
        ],
        "is_official_ats_score": False,                # always, AGENTS.md §6
        # --- additive fields (allowed within v1, ARCH §9.1) ---
        "relevant_experience": [str, ...],
        "matched_required_skills": [str, ...],
        "matched_preferred_skills": [str, ...],
        "missing_required_skills": [str, ...],
        "missing_preferred_skills": [str, ...],
        "relevant_project_details": [...],
        "relevant_experience_details": [...],
    }

``schemas.py`` integration mapping is documented in the Task 04/05 report:
the core fields map 1:1 onto ``AnalysisReportResponse`` (§9.4); the plain
string lists are provided for consumers that want ``list[str]`` views of
``matched_skills``/``missing_skills``, and the ``*_details`` fields carry the
JD-requirement mapping behind the §9.4 ``relevant_projects`` name list.

Hallucination guardrail (AGENTS.md §5/§6): a skill is reported matched only
with at least one resume-section citation plus a verbatim evidence snippet
from that section; no citation, no claim.  Suggestions are fixed templates
that may reference only (a) skills the JD asks for (as gaps to discuss, never
as facts to assert) and (b) skills/projects/experience actually evidenced in
the resume (e.g. surfacing a buried-but-true skill).  Nothing here invents
experience, employers, dates, or metrics.
"""

from __future__ import annotations

import datetime as _datetime
import re

try:  # package import (backend.services.resume_analyzer)
    from .jd_parser import (
        canonical_skill_key,
        extract_jd_from_dict_or_text,
        extract_text_from_plaintext,
        find_skill_match,
        find_skills_in_text,
        is_known_skill,
        normalize_skill_name,
        parse_jd,
    )
except ImportError:  # direct module import (services run as scripts / tests)
    from jd_parser import (  # type: ignore[no-redef]
        canonical_skill_key,
        extract_jd_from_dict_or_text,
        extract_text_from_plaintext,
        find_skill_match,
        find_skills_in_text,
        is_known_skill,
        normalize_skill_name,
        parse_jd,
    )

__all__ = [
    "REQUIRED_SKILL_WEIGHT",
    "PREFERRED_SKILL_WEIGHT",
    "KEYWORD_WEIGHT",
    "EXPERIENCE_SIGNAL_WEIGHT",
    "CLAIMED_SECTION_TYPES",
    "match_resume_jd",
    "analyze_resume_jd",
    "match_resume_to_jd",
]

# ---------------------------------------------------------------------------
# Compatibility-score weights (named constants; ARCH §5.3/§9.4).  Required
# coverage outweighs preferred coverage, which outweighs keyword presence.
# When a component has no JD data it is excluded and the available weights
# are renormalised proportionally to sum to 100; every breakdown entry's
# explanation states its counts and whether renormalisation happened, and
# the points always sum exactly to ``compatibility_score``.
# ---------------------------------------------------------------------------

REQUIRED_SKILL_WEIGHT = 50.0
PREFERRED_SKILL_WEIGHT = 25.0
KEYWORD_WEIGHT = 15.0
EXPERIENCE_SIGNAL_WEIGHT = 10.0

_COMPONENT_ORDER = ("required_skills", "preferred_skills", "keywords", "experience_signal")
_BASE_WEIGHTS = {
    "required_skills": REQUIRED_SKILL_WEIGHT,
    "preferred_skills": PREFERRED_SKILL_WEIGHT,
    "keywords": KEYWORD_WEIGHT,
    "experience_signal": EXPERIENCE_SIGNAL_WEIGHT,
}

# Claimed-skill rule (task brief + resume-intelligence skill): a skill counts
# as claimed only when evidenced in the resume's skills, projects, or
# experience sections.  Internships are work experience and count with
# experience.  Summary/objective prose, education, certifications, and
# personal-info text do NOT by themselves credit a skill.
CLAIMED_SECTION_TYPES = frozenset({"skills", "projects", "experience", "internship"})

_SECTION_TYPE_MAP = {
    "skill": "skills",
    "skills": "skills",
    "technical_skills": "skills",
    "technicalskills": "skills",
    "project": "projects",
    "projects": "projects",
    "experience": "experience",
    "work_experience": "experience",
    "employment": "experience",
    "employment_history": "experience",
    "internship": "internship",
    "internships": "internship",
}


# ---------------------------------------------------------------------------
# Input coercion / flattening helpers
# ---------------------------------------------------------------------------

def _coerce_to_dict(obj: object) -> dict:
    if obj is None:
        return {}
    if isinstance(obj, dict):
        return dict(obj)
    if isinstance(obj, (str, bytes, bytearray)):
        return {"plain_text": extract_text_from_plaintext(obj)}
    model_dump = getattr(obj, "model_dump", None)
    if callable(model_dump):
        dumped = model_dump()
        return dict(dumped) if isinstance(dumped, dict) else {}
    if hasattr(obj, "__dict__"):
        return {k: v for k, v in vars(obj).items() if not k.startswith("_")}
    return {}


def _coerce_jd_dict(obj: object) -> dict:
    if isinstance(obj, str) or isinstance(obj, (bytes, bytearray)):
        return parse_jd(obj)
    jd = _coerce_to_dict(obj)
    has_skill_lists = "required_skills" in jd or "preferred_skills" in jd
    has_raw = any(jd.get(k) for k in ("raw_text", "text", "content", "jd_text"))
    if not has_skill_lists and has_raw:
        # Fill structured fields deterministically from the raw JD text.
        return extract_jd_from_dict_or_text(jd)
    return jd


def _clean_item_text(value: object) -> str:
    cleaned = re.sub(r"\s+", " ", str(value)).strip()
    cleaned = cleaned.strip("•-*·\t ").strip()
    return cleaned.strip(".,;:")


def _explicit_skill_items(value: object, category: str | None = None) -> list[tuple[str, str | None]]:
    """Flatten any skills structure into ``(item_as_written, category)`` pairs."""
    out: list[tuple[str, str | None]] = []
    if value is None:
        return out
    if isinstance(value, str):
        for piece in re.split(r"[,\n;]", value):
            cleaned = _clean_item_text(piece)
            if cleaned:
                out.append((cleaned, category))
        return out
    if isinstance(value, dict):
        for list_key in ("items", "skills", "values", "skill_list"):
            if list_key in value:
                cat = category or value.get("category") or value.get("name")
                return _explicit_skill_items(value.get(list_key), str(cat) if cat else category)
        for name_key in ("name", "skill", "title", "value"):
            if value.get(name_key):
                cleaned = _clean_item_text(value[name_key])
                if cleaned:
                    out.append((cleaned, category))
                return out
        # Mapping form: {category: [items]} or {skill: level}
        for key, sub in value.items():
            if isinstance(sub, (list, tuple, set, str)):
                out.extend(_explicit_skill_items(sub, str(key)))
            elif isinstance(sub, (int, float, bool)) or sub is None:
                cleaned = _clean_item_text(key)
                if cleaned:
                    out.append((cleaned, category))
            else:
                out.extend(_explicit_skill_items(sub, str(key)))
        return out
    if isinstance(value, (list, tuple, set)):
        for entry in value:
            out.extend(_explicit_skill_items(entry, category))
        return out
    cleaned = _clean_item_text(value)
    if cleaned:
        out.append((cleaned, category))
    return out


def _jd_skill_list(value: object) -> list[str]:
    """Normalised, de-duplicated JD skill display names from any shape."""
    out: list[str] = []
    seen: set[str] = set()
    for item_as_written, _category in _explicit_skill_items(value):
        display = normalize_skill_name(item_as_written)
        key = canonical_skill_key(display)
        if display and key and key not in seen:
            seen.add(key)
            out.append(display)
    return out


def _values_text(entry: dict, keys: tuple[str, ...]) -> str:
    parts: list[str] = []

    def collect(value: object) -> None:
        if isinstance(value, str):
            if value.strip():
                parts.append(value.strip())
        elif isinstance(value, (list, tuple, set)):
            for sub in value:
                collect(sub)
        elif isinstance(value, dict):
            for sub in value.values():
                collect(sub)
        elif value is not None:
            parts.append(str(value))

    for key in keys:
        if key in entry:
            collect(entry[key])
    deduped: list[str] = []
    seen: set[str] = set()
    for part in parts:
        marker = part.lower()
        if marker not in seen:
            seen.add(marker)
            deduped.append(part)
    return "\n".join(deduped)


def _entry_label(entry: object, kind: str, index: int) -> str:
    fallback = f"{kind}[{index + 1}]"
    if isinstance(entry, str):
        first_line = entry.strip().split("\n")[0].strip("•-*· ")
        return re.sub(r"\s+", " ", first_line)[:80] or fallback
    if not isinstance(entry, dict):
        return fallback
    if kind == "projects":
        for key in ("name", "title", "project_name", "project"):
            if entry.get(key):
                return _clean_item_text(entry[key])
        return fallback
    title = ""
    for key in ("job_title", "title", "role", "position"):
        if entry.get(key):
            title = _clean_item_text(entry[key])
            break
    company = ""
    for key in ("company", "employer", "organization", "organisation", "org"):
        if entry.get(key):
            company = _clean_item_text(entry[key])
            break
    if title and company:
        return f"{title} @ {company}"
    return title or company or fallback


_PROJECT_TEXT_KEYS = (
    "name", "title", "technologies", "technology", "tools", "skills",
    "languages", "frameworks", "description", "summary", "bullets",
    "highlights", "responsibilities",
)
_EXPERIENCE_TEXT_KEYS = (
    "job_title", "title", "role", "position", "description", "summary",
    "bullets", "highlights", "responsibilities", "achievements", "duties",
)


def _entry_search_text(entry: object, kind: str) -> str:
    if isinstance(entry, str):
        return entry.strip()
    if isinstance(entry, dict):
        keys = _PROJECT_TEXT_KEYS if kind == "projects" else _EXPERIENCE_TEXT_KEYS
        return _values_text(entry, keys)
    return ""


def _entry_list(resume: dict, *keys: str) -> list[object]:
    out: list[object] = []
    for key in keys:
        value = resume.get(key)
        if isinstance(value, (list, tuple)):
            out.extend(value)
        elif value is not None:
            out.append(value)
    return out


# ---------------------------------------------------------------------------
# Claimed-evidence sources (skills / projects / experience / internships)
# ---------------------------------------------------------------------------

def _normalise_section_type(raw_type: object, heading: object) -> str:
    cleaned = re.sub(r"[\s\-]+", "_", str(raw_type or "").strip().lower()).strip("_")
    if cleaned in _SECTION_TYPE_MAP:
        return _SECTION_TYPE_MAP[cleaned]
    heading_lower = str(heading or "").lower()
    if "skill" in heading_lower:
        return "skills"
    if "project" in heading_lower:
        return "projects"
    if "internship" in heading_lower:
        return "internship"
    if "experience" in heading_lower:
        return "experience"
    return cleaned


def _build_sources(resume: dict) -> tuple[list[dict], list[dict], list[dict], list[dict]]:
    """Return (claimed_sources, project_entries, experience_entries, internship_entries).

    Entry records: ``{"kind", "label", "citation", "text", "raw", "index"}``.
    Sources: ``{"section_type", "citation", "text", "is_explicit_skill",
    "entry_kind", "entry_label"}``.  Built in priority order skills ->
    projects -> experience -> internship so citations are stable.
    """
    sources: list[dict] = []
    seen_signatures: set[tuple[str, str]] = set()

    def add_source(source: dict) -> None:
        text = source.get("text") or ""
        if not str(text).strip():
            return
        signature = (source["section_type"], re.sub(r"\s+", " ", str(text).strip().lower()))
        if signature in seen_signatures:
            return
        seen_signatures.add(signature)
        sources.append(source)

    # --- skills (explicit items, as written) ---
    skill_seen: set[str] = set()
    for item_as_written, category in _explicit_skill_items(resume.get("skills")):
        marker = item_as_written.lower()
        if marker in skill_seen:
            continue
        skill_seen.add(marker)
        citation = f"skills: {category}" if category else "skills"
        add_source(
            {
                "section_type": "skills",
                "citation": citation,
                "text": item_as_written,
                "is_explicit_skill": True,
                "entry_kind": None,
                "entry_label": None,
            }
        )

    # --- projects / experience / internships (structured entries) ---
    project_entries: list[dict] = []
    for idx, entry in enumerate(_entry_list(resume, "projects")):
        label = _entry_label(entry, "projects", idx)
        citation = f"projects: {label}" if label else "projects"
        text = _entry_search_text(entry, "projects")
        record = {"kind": "projects", "label": label, "citation": citation, "text": text, "raw": entry, "index": idx}
        project_entries.append(record)
        if text.strip():
            add_source(
                {
                    "section_type": "projects",
                    "citation": citation,
                    "text": text,
                    "is_explicit_skill": False,
                    "entry_kind": "projects",
                    "entry_label": label,
                }
            )

    experience_entries: list[dict] = []
    for idx, entry in enumerate(_entry_list(resume, "experience", "work_experience", "employment")):
        label = _entry_label(entry, "experience", idx)
        citation = f"experience: {label}" if label else "experience"
        text = _entry_search_text(entry, "experience")
        record = {"kind": "experience", "label": label, "citation": citation, "text": text, "raw": entry, "index": idx}
        experience_entries.append(record)
        if text.strip():
            add_source(
                {
                    "section_type": "experience",
                    "citation": citation,
                    "text": text,
                    "is_explicit_skill": False,
                    "entry_kind": "experience",
                    "entry_label": label,
                }
            )

    internship_entries: list[dict] = []
    for idx, entry in enumerate(_entry_list(resume, "internships", "internship")):
        label = _entry_label(entry, "internship", idx)
        citation = f"internship: {label}" if label else "internship"
        text = _entry_search_text(entry, "internship")
        record = {"kind": "internship", "label": label, "citation": citation, "text": text, "raw": entry, "index": idx}
        internship_entries.append(record)
        if text.strip():
            add_source(
                {
                    "section_type": "internship",
                    "citation": citation,
                    "text": text,
                    "is_explicit_skill": False,
                    "entry_kind": "internship",
                    "entry_label": label,
                }
            )

    # --- canonical sections[] text blocks (ARCH §9.4) ---
    sections = resume.get("sections")
    if isinstance(sections, (list, tuple)):
        for section in sections:
            if isinstance(section, str):
                continue
            if not isinstance(section, dict):
                continue
            raw_type = section.get("section_type") or section.get("type") or section.get("category")
            heading = section.get("heading") or section.get("title") or section.get("name")
            section_type = _normalise_section_type(raw_type, heading)
            if section_type not in CLAIMED_SECTION_TYPES:
                continue
            text = ""
            for key in ("text", "content", "body", "description"):
                if section.get(key):
                    text = str(section[key])
                    break
            if not text.strip():
                continue
            citation = f"{section_type}: {heading}" if heading else section_type
            add_source(
                {
                    "section_type": section_type,
                    "citation": str(citation).strip(),
                    "text": text,
                    "is_explicit_skill": False,
                    "entry_kind": None,
                    "entry_label": None,
                }
            )

    # --- raw-text fallback (only when no claimed source exists at all) ---
    if not sources:
        for key in ("plain_text", "raw_text", "text"):
            value = resume.get(key)
            if isinstance(value, str) and value.strip():
                add_source(
                    {
                        "section_type": "resume_text",
                        "citation": "resume_text",
                        "text": value,
                        "is_explicit_skill": False,
                        "entry_kind": None,
                        "entry_label": None,
                    }
                )
                break

    return sources, project_entries, experience_entries, internship_entries


def _evidence_snippet(text: str, start: int, end: int) -> str:
    lo = max(0, start - 70)
    hi = min(len(text), end + 70)
    snippet = re.sub(r"\s+", " ", text[lo:hi]).strip()
    if lo > 0:
        snippet = "…" + snippet
    if hi < len(text):
        snippet = snippet + "…"
    return snippet


def _match_skill(skill_display: str, sources: list[dict]) -> tuple[list[str], list[str], list[str], list[dict]]:
    """Search claimed sources for one JD skill.

    Returns ``(citations, evidence_snippets, matched_terms, hits)`` where
    each hit is ``{"citation", "section_type", "evidence", "term"}``.
    Explicit skills-list items also match by canonical key equality, so a
    listed ``go`` still credits Go even though the case-sensitive text
    pattern for the common-word alias ``Go`` would not match lowercase.
    """
    target_key = canonical_skill_key(skill_display)
    hits: list[dict] = []
    seen_hits: set[tuple[str, str]] = set()
    for source in sources:
        text = str(source["text"])
        match = find_skill_match(text, skill_display)
        if match is None and source["is_explicit_skill"] and canonical_skill_key(text) == target_key:
            match = {"text": text.strip(), "start": 0, "end": len(text)}
        if match is None:
            continue
        if source["is_explicit_skill"]:
            evidence = _clean_item_text(text)
            term = _clean_item_text(text)
        else:
            evidence = _evidence_snippet(text, int(match["start"]), int(match["end"]))
            term = _clean_item_text(match["text"])
        marker = (source["citation"], evidence.lower())
        if marker in seen_hits:
            continue
        seen_hits.add(marker)
        hits.append(
            {
                "citation": source["citation"],
                "section_type": source["section_type"],
                "evidence": evidence,
                "term": term,
                "entry_kind": source.get("entry_kind"),
                "entry_label": source.get("entry_label"),
            }
        )

    citations: list[str] = []
    evidence_list: list[str] = []
    terms: list[str] = []
    for hit in hits:
        if hit["citation"] not in citations:
            citations.append(hit["citation"])
        if hit["evidence"] not in evidence_list:
            evidence_list.append(hit["evidence"])
        if hit["term"] and hit["term"] not in terms:
            terms.append(hit["term"])
    return citations, evidence_list[:3], terms, hits


# ---------------------------------------------------------------------------
# Experience-signal helpers
# ---------------------------------------------------------------------------

_MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}
_MONTH_NAMES = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec"
_DATE_RANGE_RE = re.compile(
    r"(?:(" + _MONTH_NAMES + r")[a-z]*\.?\s*)?(\d{4})\s*(?:-|–|—|to)\s*"
    r"(?:(" + _MONTH_NAMES + r")[a-z]*\.?\s*)?(\d{4}|Present|Current|Now)",
    re.IGNORECASE,
)
_DURATION_YEARS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:years?|yrs?)\b", re.IGNORECASE)
_WORD_NUMBERS_SMALL = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}


def _month_number(token: str | None) -> int:
    if not token:
        return 1
    return _MONTHS.get(token.strip().lower()[:4].rstrip("."), _MONTHS.get(token.strip().lower()[:3], 1))


def _duration_from_text(text: str) -> float | None:
    range_match = _DATE_RANGE_RE.search(text)
    if range_match:
        start_month = _month_number(range_match.group(1))
        start_year = int(range_match.group(2))
        end_token = range_match.group(4)
        if end_token.lower() in ("present", "current", "now"):
            today = _datetime.date.today()
            end_year, end_month = today.year, today.month
        else:
            end_month = _month_number(range_match.group(3))
            end_year = int(end_token)
        years = (end_year - start_year) + (end_month - start_month) / 12.0
        return max(0.0, years)
    duration_match = _DURATION_YEARS_RE.search(text)
    if duration_match:
        return float(duration_match.group(1))
    return None


def _entry_duration(record: dict) -> float | None:
    raw = record["raw"]
    date_texts: list[str] = []
    if isinstance(raw, dict):
        for key in ("dates", "date", "duration", "period", "timeframe", "years"):
            if raw.get(key) is not None:
                date_texts.append(str(raw[key]))
    elif isinstance(raw, str):
        date_texts.append(raw)
    for date_text in date_texts:
        parsed = _duration_from_text(date_text)
        if parsed is not None:
            return parsed
    # Fallback: a range/duration inside the entry's own text.
    return _duration_from_text(record.get("text") or "")


def _jd_min_years(text: str) -> float | None:
    if not text:
        return None
    range_match = re.search(
        r"\b(\d{1,2})\s*(?:-|–|—|to)\s*(\d{1,2})\s*(?:years?|yrs?)\b", text, re.IGNORECASE
    )
    if range_match:
        return float(range_match.group(1))
    plain_match = re.search(r"\b(\d{1,2})\+?\s*(?:years?|yrs?)\b", text, re.IGNORECASE)
    if plain_match:
        return float(plain_match.group(1))
    word_match = re.search(
        r"\b(one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:years?|yrs?)\b",
        text,
        re.IGNORECASE,
    )
    if word_match:
        return float(_WORD_NUMBERS_SMALL[word_match.group(1).lower()])
    return None


# ---------------------------------------------------------------------------
# Score breakdown
# ---------------------------------------------------------------------------

def _build_score(
    fractions: dict[str, float | None],
    details: dict[str, str],
) -> tuple[float, list[dict]]:
    available = {c: f for c, f in fractions.items() if f is not None}
    breakdown: list[dict] = []

    if not available:
        for component in _COMPONENT_ORDER:
            breakdown.append(
                {
                    "component": component,
                    "points": 0.0,
                    "max_points": 0.0,
                    "explanation": (
                        f"Unavailable — {details[component]} "
                        "No component has JD data, so no points can be awarded."
                    ),
                }
            )
        return 0.0, breakdown

    total_base = sum(_BASE_WEIGHTS[c] for c in available)
    scale = 100.0 / total_base if total_base else 0.0
    renormalised = abs(scale - 1.0) > 1e-9

    max_points: dict[str, float] = {}
    for component in available:
        max_points[component] = round(_BASE_WEIGHTS[component] * scale, 2)
    drift = round(100.0 - sum(max_points.values()), 2)
    if drift and max_points:
        largest = max(_COMPONENT_ORDER, key=lambda c: max_points.get(c, 0.0))
        max_points[largest] = round(max_points[largest] + drift, 2)

    for component in _COMPONENT_ORDER:
        if component not in available:
            breakdown.append(
                {
                    "component": component,
                    "points": 0.0,
                    "max_points": 0.0,
                    "explanation": (
                        f"Unavailable — {details[component]} "
                        "Excluded; weights are renormalised over the available components."
                    ),
                }
            )
            continue
        fraction = min(1.0, max(0.0, float(available[component])))
        points = round(max_points[component] * fraction, 2)
        explanation = (
            f"{details[component]} Worth {points:.2f} of {max_points[component]:.2f} points "
            f"(base weight {_BASE_WEIGHTS[component]:g}"
            + (", renormalised over available components" if renormalised else "")
            + ")."
        )
        breakdown.append(
            {
                "component": component,
                "points": points,
                "max_points": max_points[component],
                "explanation": explanation,
            }
        )

    headline = round(sum(entry["points"] for entry in breakdown), 2)
    return min(100.0, max(0.0, headline)), breakdown


# ---------------------------------------------------------------------------
# Relevant projects / experience mapping
# ---------------------------------------------------------------------------

def _relevant_entries(
    records: list[dict],
    jd_skills_in_order: list[str],
) -> list[dict]:
    mapped: list[dict] = []
    for record in records:
        text = record.get("text") or ""
        if not text.strip():
            continue
        matched: list[str] = []
        evidence: list[str] = []
        for skill in jd_skills_in_order:
            match = find_skill_match(text, skill)
            if match is not None:
                # Explicit-key equality cannot apply here (entry text is
                # prose), except a technologies list joined into the text,
                # which find_skill_match already covers boundary-aware.
                matched.append(skill)
                snippet = _evidence_snippet(text, int(match["start"]), int(match["end"]))
                if snippet not in evidence:
                    evidence.append(snippet)
        if matched:
            mapped.append(
                {
                    "label": record["label"],
                    "citation": record["citation"],
                    "matched_skills": matched,
                    "evidence": evidence[:3],
                    "_index": record["index"],
                }
            )
    mapped.sort(key=lambda item: (-len(item["matched_skills"]), item["_index"]))
    for item in mapped:
        item.pop("_index", None)
    return mapped


# ---------------------------------------------------------------------------
# Suggestions (fixed templates; resume-present facts + JD gaps only)
# ---------------------------------------------------------------------------

def _build_suggestions(
    *,
    matched_required: list[str],
    missing_required: list[str],
    missing_preferred: list[str],
    buried: list[dict],
    missing_keywords: list[str],
    jd_experience_text: str | None,
    jd_min_years: float | None,
    experience_entry_count: int,
    parsed_durations: list[float],
    has_claimed_sources: bool,
    has_any_jd_signal: bool,
) -> list[dict]:
    suggestions: list[dict] = []

    if not has_claimed_sources:
        suggestions.append(
            {
                "category": "insufficient_information",
                "message": (
                    "No skills, projects, or experience evidence was found in the resume dict, "
                    "so no skill could be credited as matched. Provide a parsed resume with "
                    "those sections (claimed-skill rule) and re-run the analysis."
                ),
                "related_skills": [],
            }
        )

    if missing_required:
        suggestions.append(
            {
                "category": "required_skill_gap",
                "message": (
                    "No evidence of the following required skill(s) was found in your skills, "
                    f"projects, or experience sections: {', '.join(missing_required)}. Add any "
                    "of these only if you can truthfully evidence them from your own "
                    "experience — do not add skills you do not hold."
                ),
                "related_skills": list(missing_required),
            }
        )

    for item in buried[:10]:
        term = item["terms"][0] if item["terms"] else item["skill"]
        first_citation = item["hits"][0]["citation"] if item["hits"] else "your resume"
        suggestions.append(
            {
                "category": "surface_buried_skill",
                "message": (
                    f"{item['skill']} is evidenced in {first_citation} but is not listed in "
                    f"your skills section. Consider adding it to the skills section using the "
                    f"term already in your resume (\"{term}\") so reviewers find it quickly."
                ),
                "related_skills": [item["skill"]],
            }
        )

    if missing_preferred:
        suggestions.append(
            {
                "category": "preferred_skill_gap",
                "message": (
                    "No evidence of the following preferred skill(s) was found in your skills, "
                    f"projects, or experience sections: {', '.join(missing_preferred)}. These "
                    "are lower priority than required skills; add any only where your resume "
                    "already evidences them."
                ),
                "related_skills": list(missing_preferred),
            }
        )

    if missing_keywords:
        shown = missing_keywords[:8]
        suffix = "" if len(missing_keywords) <= 8 else f" (and {len(missing_keywords) - 8} more)"
        suggestions.append(
            {
                "category": "keyword_coverage",
                "message": (
                    f"These JD keywords were not found in your claimed resume sections: "
                    f"{', '.join(shown)}{suffix}. Use a keyword only where your resume already "
                    "evidences it — for example by surfacing a matching project or experience "
                    "bullet — do not insert unsupported keywords."
                ),
                "related_skills": list(shown),
            }
        )

    total_years = sum(parsed_durations) if parsed_durations else None
    if jd_experience_text and experience_entry_count == 0 and has_claimed_sources:
        excerpt = re.sub(r"\s+", " ", jd_experience_text).strip()[:160]
        suggestions.append(
            {
                "category": "experience_evidence",
                "message": (
                    f"The JD mentions experience requirements (\"{excerpt}\"), but no "
                    "experience or internship entries were found in the resume dict. If you "
                    "have relevant experience, add the actual role or projects; do not invent "
                    "employment history."
                ),
                "related_skills": [],
            }
        )
    elif jd_min_years is not None and total_years is not None and total_years < jd_min_years:
        suggestions.append(
            {
                "category": "experience_evidence",
                "message": (
                    f"The JD asks for about {jd_min_years:g}+ years of experience, while the "
                    f"dates in the resume dict parse to about {total_years:.1f} years "
                    "(overlapping roles may double-count). Check that the dates are complete "
                    "and accurate; do not change dates to inflate experience."
                ),
                "related_skills": [],
            }
        )
    elif jd_min_years is not None and not parsed_durations and experience_entry_count > 0:
        suggestions.append(
            {
                "category": "experience_evidence",
                "message": (
                    "Experience durations could not be parsed from the dates in the resume "
                    f"dict, so the JD's ~{jd_min_years:g}-year requirement was not verified. "
                    "Make start/end dates explicit where they are accurate."
                ),
                "related_skills": [],
            }
        )

    if not has_any_jd_signal:
        suggestions.append(
            {
                "category": "insufficient_information",
                "message": (
                    "No JD skills, keywords, or experience requirements were found, so no "
                    "compatibility evidence could be computed. Provide a job description and "
                    "re-run the analysis."
                ),
                "related_skills": [],
            }
        )

    if not suggestions and matched_required:
        suggestions.append(
            {
                "category": "emphasise_strengths",
                "message": (
                    "Your resume already evidences these required skills: "
                    f"{', '.join(matched_required)}. Keep that evidence prominent and "
                    "tailor emphasis to the JD without adding new claims."
                ),
                "related_skills": list(matched_required),
            }
        )

    return suggestions


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def match_resume_jd(parsed_resume: object, parsed_jd: object) -> dict:
    """Match a parsed resume against a parsed JD (ARCH §5.3 ``AnalysisReport``).

    Both arguments are plain dicts in the §5.1/§5.2 shapes (Pydantic objects
    with ``model_dump()`` are also accepted).  Deterministic and keyless:
    identical inputs always produce identical outputs.
    """
    resume = _coerce_to_dict(parsed_resume)
    jd = _coerce_jd_dict(parsed_jd)

    required_skills = _jd_skill_list(jd.get("required_skills"))
    required_keys = {canonical_skill_key(s) for s in required_skills}
    preferred_skills = [
        s for s in _jd_skill_list(jd.get("preferred_skills"))
        if canonical_skill_key(s) not in required_keys
    ]

    keywords: list[str] = []
    seen_keyword_keys: set[str] = set()
    for kw in _explicit_skill_items(jd.get("keywords")):
        display = normalize_skill_name(kw[0])
        key = canonical_skill_key(display)
        if display and key and key not in seen_keyword_keys:
            seen_keyword_keys.add(key)
            keywords.append(display)

    sources, project_entries, experience_entries, internship_entries = _build_sources(resume)

    # Every lexicon skill claimed anywhere in the claimed sections, plus the
    # canonical key of each explicit skills-list item (covers capitalisation
    # edge cases such as a listed lowercase "go").
    claimed_keys: set[str] = set()
    for source in sources:
        for found in find_skills_in_text(str(source["text"])):
            claimed_keys.add(canonical_skill_key(found))
        if source["is_explicit_skill"]:
            claimed_keys.add(canonical_skill_key(str(source["text"])))

    # --- matched / missing skills (required first, JD order within tier) ---
    matched_skills: list[dict] = []
    missing_skills: list[dict] = []
    matched_records: list[dict] = []
    plain_matched: dict[str, list[str]] = {"required": [], "preferred": []}
    plain_missing: dict[str, list[str]] = {"required": [], "preferred": []}

    for requirement, skill_list in (("required", required_skills), ("preferred", preferred_skills)):
        for skill in skill_list:
            citations, evidence, terms, hits = _match_skill(skill, sources)
            if hits:
                matched_skills.append(
                    {
                        "skill": skill,
                        "requirement": requirement,
                        "sections": citations,
                        "evidence": evidence,
                    }
                )
                matched_records.append(
                    {"skill": skill, "requirement": requirement, "hits": hits, "terms": terms}
                )
                plain_matched[requirement].append(skill)
            else:
                # No citation in any claimed section: reported missing, with
                # the JD requirement itself as the traceable source.  The
                # resume is never credited for this skill.
                missing_skills.append({"skill": skill, "requirement": requirement})
                plain_missing[requirement].append(skill)

    # --- keyword coverage (lexicon-normalised, then free phrases) ---
    present_keywords: list[str] = []
    missing_keywords: list[str] = []
    for keyword in keywords:
        if is_known_skill(keyword):
            present = canonical_skill_key(keyword) in claimed_keys
        else:
            present = any(
                find_skill_match(str(source["text"]), keyword) is not None for source in sources
            )
        (present_keywords if present else missing_keywords).append(keyword)

    missing_skill_keys = {
        canonical_skill_key(s) for s in plain_missing["required"] + plain_missing["preferred"]
    }
    suggestion_keywords = [
        kw for kw in missing_keywords if canonical_skill_key(kw) not in missing_skill_keys
    ]

    # --- experience signal (presence first; parsed years when available) ---
    exp_obj = jd.get("experience_requirements")
    if isinstance(exp_obj, (list, tuple)):
        jd_exp_text: str | None = "; ".join(
            _clean_item_text(part) for part in exp_obj if _clean_item_text(part)
        ) or None
    elif exp_obj is not None and str(exp_obj).strip():
        jd_exp_text = re.sub(r"\s+", " ", str(exp_obj)).strip()
    else:
        jd_exp_text = None

    raw_jd_text = ""
    for key in ("raw_text", "text", "content", "jd_text"):
        if isinstance(jd.get(key), str) and jd[key].strip():
            raw_jd_text = jd[key]
            break
    jd_min_years = _jd_min_years(jd_exp_text or "") or _jd_min_years(raw_jd_text)
    jd_mentions_experience = bool(
        jd_exp_text
        or jd_min_years is not None
        or re.search(r"\bexperience\b", raw_jd_text, re.IGNORECASE)
    )

    experience_records = list(experience_entries) + list(internship_entries)
    parsed_durations: list[float] = []
    for record in experience_records:
        duration = _entry_duration(record)
        if duration is not None:
            parsed_durations.append(duration)
    total_years = sum(parsed_durations) if parsed_durations else None

    evaluated_signals: list[bool] = []
    if jd_mentions_experience:
        evaluated_signals.append(len(experience_records) > 0)
    if jd_min_years is not None and parsed_durations:
        evaluated_signals.append(bool(total_years is not None and total_years >= jd_min_years))
    experience_fraction = (
        (sum(1 for ok in evaluated_signals if ok) / len(evaluated_signals))
        if evaluated_signals
        else None
    )

    if not jd_mentions_experience:
        experience_detail = "The JD does not state experience requirements."
    elif jd_min_years is not None and total_years is not None:
        experience_detail = (
            f"The JD requires about {jd_min_years:g}+ years of experience; dates in the "
            f"resume parse to about {total_years:.1f} years across "
            f"{len(experience_records)} experience/internship entr"
            f"{'y' if len(experience_records) == 1 else 'ies'} "
            "(overlapping roles may double-count)."
        )
    elif jd_min_years is not None and experience_records:
        experience_detail = (
            f"The JD requires about {jd_min_years:g}+ years of experience and the resume has "
            f"{len(experience_records)} experience/internship entr"
            f"{'y' if len(experience_records) == 1 else 'ies'}, but their durations could not "
            "be parsed, so only experience presence is credited."
        )
    elif experience_records:
        experience_detail = (
            "The JD mentions experience and the resume has "
            f"{len(experience_records)} experience/internship entr"
            f"{'y' if len(experience_records) == 1 else 'ies'}; no numeric years requirement "
            "was parsed, so only experience presence is credited."
        )
    else:
        experience_detail = (
            "The JD mentions experience requirements but the resume has no "
            "experience/internship entries."
        )

    # --- score ---
    fractions: dict[str, float | None] = {
        "required_skills": (
            len(plain_matched["required"]) / len(required_skills) if required_skills else None
        ),
        "preferred_skills": (
            len(plain_matched["preferred"]) / len(preferred_skills) if preferred_skills else None
        ),
        "keywords": (len(present_keywords) / len(keywords) if keywords else None),
        "experience_signal": experience_fraction,
    }
    details = {
        "required_skills": (
            f"{len(plain_matched['required'])} of {len(required_skills)} required skills "
            "evidenced in the resume's skills, projects, or experience sections."
            if required_skills else "No required skills in the JD."
        ),
        "preferred_skills": (
            f"{len(plain_matched['preferred'])} of {len(preferred_skills)} preferred skills "
            "evidenced in the resume's skills, projects, or experience sections."
            if preferred_skills else "No preferred skills in the JD."
        ),
        "keywords": (
            f"{len(present_keywords)} of {len(keywords)} JD keywords found in the claimed "
            "resume sections (skills, projects, experience)."
            if keywords else "No keywords in the JD."
        ),
        "experience_signal": experience_detail,
    }
    compatibility_score, score_breakdown = _build_score(fractions, details)

    # --- relevant projects / experience mapped to JD skills ---
    jd_skills_in_order = list(required_skills) + list(preferred_skills)
    relevant_project_details = [
        {
            "name": item["label"],
            "matched_skills": item["matched_skills"],
            "sections": [item["citation"]],
            "evidence": item["evidence"],
        }
        for item in _relevant_entries(project_entries, jd_skills_in_order)
    ]
    relevant_experience_details = [
        {
            "label": item["label"],
            "matched_skills": item["matched_skills"],
            "sections": [item["citation"]],
            "evidence": item["evidence"],
        }
        for item in _relevant_entries(experience_records, jd_skills_in_order)
    ]

    # --- suggestions (buried = matched outside the skills section) ---
    buried = [
        record
        for record in matched_records
        if record["hits"] and all(hit["section_type"] != "skills" for hit in record["hits"])
    ]

    suggestions = _build_suggestions(
        matched_required=plain_matched["required"],
        missing_required=plain_missing["required"],
        missing_preferred=plain_missing["preferred"],
        buried=buried,
        missing_keywords=suggestion_keywords,
        jd_experience_text=jd_exp_text,
        jd_min_years=jd_min_years,
        experience_entry_count=len(experience_records),
        parsed_durations=parsed_durations,
        has_claimed_sources=bool(sources),
        has_any_jd_signal=bool(
            required_skills or preferred_skills or keywords or jd_exp_text or jd_mentions_experience
        ),
    )

    return {
        "compatibility_score": compatibility_score,
        "score_breakdown": score_breakdown,
        "matched_skills": matched_skills,
        "missing_skills": missing_skills,
        "relevant_projects": [item["name"] for item in relevant_project_details],
        "suggestions": suggestions,
        "is_official_ats_score": False,
        # Additive v1 fields (see module docstring for schemas.py mapping).
        "relevant_experience": [item["label"] for item in relevant_experience_details],
        "matched_required_skills": plain_matched["required"],
        "matched_preferred_skills": plain_matched["preferred"],
        "missing_required_skills": plain_missing["required"],
        "missing_preferred_skills": plain_missing["preferred"],
        "relevant_project_details": relevant_project_details,
        "relevant_experience_details": relevant_experience_details,
    }


# Friendly aliases for integration callers; match_resume_jd is the contract name.
analyze_resume_jd = match_resume_jd
match_resume_to_jd = match_resume_jd