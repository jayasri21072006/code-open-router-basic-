"""Deterministic job-description parsing (Tasks 04, Milestone 2/3 Track B).

Pure standard library only (``re``); no network, no API key, no Gemini call.
This module is the deterministic half of ARCHITECTURE.md §5.2 ``ParsedJD``.
Gemini enrichment is a later integration step (Task 06): a caller may pass
the dict returned here through ``gemini_service`` (backend-developer / agent
owned) and validate the enriched result back into the same shape. Nothing in
this file imports or calls Gemini.

Output shape (exactly the ARCHITECTURE.md §5.2 core fields, plain ``dict``)::

    {
        "title": str | None,
        "required_skills": [str, ...],        # canonical display names
        "preferred_skills": [str, ...],       # canonical display names
        "experience_requirements": str | None,
        "responsibilities": [str, ...],
        "qualifications": [str, ...],
        "keywords": [str, ...],
        "raw_text": str,
    }

``schemas.py`` (Task 02 / integration owned) should add the transport fields
(``id``, ``project_id``, ``warnings``, ``created_at`` per §9.4) around this
core dict; it should not need to rename anything here.

Shared contract with document-engineer Task 03 (Adjustment D, soft
dependency): this module accepts *extracted text only*. PDF/DOCX byte
extraction is NOT implemented here. Integration point: the Task 03
text-extraction utility (``resume_parser`` / ``pdf_editor`` span extraction)
produces a ``str`` (or a dict/object carrying ``text``/``raw_text``), which is
passed to :func:`extract_jd_from_dict_or_text`. Passing raw PDF/DOCX bytes
raises ``ValueError`` pointing at that utility instead of silently decoding
binary garbage.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

__all__ = [
    "SKILL_LEXICON",
    "SKILL_ALIASES",
    "extract_text_from_plaintext",
    "extract_jd_from_dict_or_text",
    "parse_jd",
    "normalize_skill_name",
    "canonical_skill_key",
    "is_known_skill",
    "find_skills_in_text",
    "find_skill_occurrences",
    "find_skill_match",
    "text_contains_skill",
]

# ---------------------------------------------------------------------------
# Skills lexicon + alias map (shared with resume_analyzer via the public
# helpers at the bottom of this section).  Keys are canonical display names;
# values are alias phrases (the canonical itself is added automatically).
# Matching is case-insensitive and boundary-aware, except for a small set of
# canonicals whose bare alias is also a common English word (Go, React,
# Swift, ...): those aliases only match in their capitalised form so that
# JD prose (" ability to react quickly", "go above and beyond") does not
# produce phantom skills.
# ---------------------------------------------------------------------------

SKILL_LEXICON: dict[str, tuple[str, ...]] = {
    # Programming languages
    "Python": ("python3", "py"),
    "Java": (),
    "JavaScript": ("js", "ecmascript", "es6"),
    "TypeScript": ("ts",),
    "Go": ("golang",),
    "Rust": (),
    "C": (),
    "C++": ("cpp",),
    "C#": ("csharp", "c sharp"),
    "Ruby": ("ruby on rails language",),
    "PHP": (),
    "Swift": (),
    "Kotlin": (),
    "Scala": (),
    "R": ("rlang",),
    "SQL": ("mysql query language",),
    "HTML": ("html5",),
    "CSS": ("css3",),
    "Bash": ("bash scripting", "shell scripting", "shell script"),
    "Perl": (),
    "Dart": (),
    "Julia": (),
    "MATLAB": ("matlab programming",),
    # Machine learning / AI / data science
    "Machine Learning": ("ml", "machine-learning", "machine learnings"),
    "Deep Learning": ("dl", "deep neural networks", "deep neural network"),
    "Natural Language Processing": ("nlp", "natural-language-processing"),
    "Computer Vision": ("cv", "image processing"),
    "Generative AI": ("genai", "gen ai", "generative-ai"),
    "Large Language Models": ("llm", "llms", "large language model", "large language models (llms)"),
    "Transformers": ("transformer models", "huggingface transformers"),
    "PyTorch": ("pytorch framework",),
    "TensorFlow": ("tensorflow framework", "tf"),
    "scikit-learn": ("sklearn", "scikit learn"),
    "Keras": (),
    "Pandas": ("pandas library",),
    "NumPy": ("numpy library",),
    "OpenCV": ("opencv library",),
    "Hugging Face": ("huggingface", "hugging face transformers"),
    "LangChain": ("langchain framework",),
    "Prompt Engineering": ("prompt engineering techniques",),
    "MLOps": ("ml ops", "machine learning operations"),
    "Data Science": ("data scientist techniques",),
    "Reinforcement Learning": ("rl",),
    "Statistics": ("statistical analysis", "statistical modelling", "statistical modeling"),
    # Data engineering / analytics
    "PostgreSQL": ("postgres", "postgresql database", "pgsql"),
    "MySQL": ("mysql database",),
    "MongoDB": ("mongo", "mongodb database"),
    "Redis": ("redis cache",),
    "Snowflake": ("snowflake data warehouse",),
    "BigQuery": ("bigquery", "google bigquery"),
    "Apache Spark": ("spark", "pyspark", "apache spark framework"),
    "Hadoop": ("hadoop framework",),
    "Apache Kafka": ("kafka", "apache kafka framework"),
    "Airflow": ("apache airflow",),
    "Tableau": ("tableau desktop",),
    "Power BI": ("powerbi", "microsoft power bi"),
    "Microsoft Excel": ("excel", "ms excel"),
    "dbt": ("data build tool",),
    "Databricks": (),
    "ETL": ("etl pipelines", "etl pipeline", "extract transform load"),
    "Data Analysis": ("data analytics", "data analyst skills"),
    "Data Visualization": ("data visualisation", "dataviz"),
    # Web / backend / frontend
    "React": ("reactjs", "react.js"),
    "React Native": ("react-native", "reactnative"),
    "Angular": ("angularjs", "angular framework"),
    "Vue.js": ("vue", "vuejs", "vue.js framework"),
    "Node.js": ("node", "nodejs", "node.js runtime"),
    "Express.js": ("expressjs", "express.js framework"),
    "Django": ("django framework",),
    "Flask": ("flask framework",),
    "FastAPI": ("fastapi framework",),
    "Spring Boot": ("spring", "springboot", "spring framework"),
    ".NET": ("dotnet", "dot net"),
    "ASP.NET": ("asp.net core", "aspnet"),
    "Laravel": ("laravel framework",),
    "Ruby on Rails": ("rails", "ror"),
    "Next.js": ("nextjs", "next.js framework"),
    "Tailwind CSS": ("tailwind", "tailwindcss"),
    "REST API": ("rest", "restful", "rest apis", "restful apis", "restful api"),
    "GraphQL": ("graphql api",),
    "gRPC": ("grpc framework",),
    "Microservices": ("microservice", "microservices architecture"),
    "Flutter": ("flutter framework", "dart flutter"),
    # Cloud / DevOps / platforms
    "AWS": ("amazon web services", "amazon aws"),
    "Microsoft Azure": ("azure", "microsoft azure cloud"),
    "Google Cloud Platform": ("gcp", "google cloud", "google cloud platform (gcp)"),
    "CI/CD": ("ci cd", "ci-cd", "continuous integration", "continuous delivery",
              "continuous integration/deployment", "continuous integration and delivery"),
    "Docker": ("docker containers", "docker container"),
    "Kubernetes": ("k8s", "kubernetes cluster"),
    "Jenkins": ("jenkins ci",),
    "GitHub Actions": ("github actions ci",),
    "Terraform": ("terraform iac", "infrastructure as code with terraform"),
    "Ansible": ("ansible automation",),
    "Linux": ("linux operating system", "linux/unix", "unix/linux"),
    "Git": ("git version control",),
    "GitLab": ("gitlab ci",),
    "Prometheus": ("prometheus monitoring",),
    "Grafana": ("grafana dashboards",),
    # Mobile
    "Android": ("android development", "android platform"),
    "iOS": ("ios development", "apple ios"),
    # Testing / QA
    "Selenium": ("selenium webdriver",),
    "PyTest": ("pytest framework",),
    "JUnit": ("junit testing",),
    "Jest": ("jest testing framework",),
    "Cypress": ("cypress testing",),
    "Unit Testing": ("unit tests", "unit test"),
    "Test Automation": ("automated testing", "test automation framework"),
    # Methods / tools / fundamentals (kept deliberately small: these are
    # useful JD keywords but must not swamp the technical-skill signals)
    "Agile": ("agile methodology", "agile methodologies"),
    "Scrum": ("scrum framework",),
    "Jira": ("jira tool",),
    "Figma": ("figma design",),
    "Data Structures": ("data structure",),
    "Algorithms": ("algorithm",),
    "Object-Oriented Programming": ("oop", "object oriented programming", "object-oriented design"),
    "System Design": ("systems design", "system designer skills"),
    "Operating Systems": ("operating system",),
    "Networking": ("networking protocols", "computer networking"),
}

# Bare aliases that are also ordinary English words: require capitalisation.
_CASE_SENSITIVE_CANONICALS = frozenset(
    {"Go", "Rust", "C", "R", "Swift", "Dart", "Scala", "React", "Flutter", "Angular", "Apache Spark"}
)


def _phrase_pattern(phrase: str, *, case_sensitive: bool) -> "re.Pattern[str]":
    """Boundary-aware regex for one alias phrase.

    ``Java`` must not match inside ``JavaScript`` (trailing alphanumerics
    reject the hit) and ``ML`` must not match inside ``HTML`` (leading
    alphanumerics reject it).  Spaces / ``/`` / ``-`` inside a phrase match
    any of those separators, so ``CI/CD`` variants and hyphenated or
    line-wrapped phrases still match.
    """
    parts: list[str] = []
    for ch in phrase.strip():
        if ch.isspace():
            parts.append(r"\s+")
        elif ch in "/-":
            parts.append(r"[\s/\-]+")
        else:
            parts.append(re.escape(ch))
    body = r"(?<![A-Za-z0-9])" + "".join(parts) + r"(?![A-Za-z0-9])"
    return re.compile(body, 0 if case_sensitive else re.IGNORECASE)


@dataclass(frozen=True)
class _LexiconEntry:
    canonical: str
    key: str
    aliases: tuple[str, ...]          # including the canonical itself
    patterns: tuple[tuple[str, "re.Pattern[str]"], ...]  # (alias, compiled)


def _skill_key_transform(name: str) -> str:
    """Comparison key: case- and separator-insensitive canonical key."""
    lowered = name.strip().lower().strip(".,;:")
    return re.sub(r"[\s\-_]+", " ", lowered).strip()


_ENTRIES: list[_LexiconEntry] = []
SKILL_ALIASES: dict[str, str] = {}
_ENTRY_BY_KEY: dict[str, _LexiconEntry] = {}

for _canonical, _aliases in SKILL_LEXICON.items():
    _all_aliases = (_canonical,) + tuple(a for a in _aliases if a.lower() != _canonical.lower())
    _key = _skill_key_transform(_canonical)
    _patterns = []
    for _alias in _all_aliases:
        _sensitive = (
            _canonical in _CASE_SENSITIVE_CANONICALS
            and _alias.lower() == _canonical.lower()
        )
        _patterns.append((_alias, _phrase_pattern(_alias, case_sensitive=_sensitive)))
    _entry = _LexiconEntry(
        canonical=_canonical,
        key=_key,
        aliases=_all_aliases,
        patterns=tuple(_patterns),
    )
    _ENTRIES.append(_entry)
    _ENTRY_BY_KEY[_key] = _entry
    for _alias in _all_aliases:
        SKILL_ALIASES[_skill_key_transform(_alias)] = _canonical


def normalize_skill_name(name: object) -> str:
    """Return the canonical display name for a skill string.

    Known aliases collapse to their canonical (``ML`` -> ``Machine
    Learning``, ``Postgres`` -> ``PostgreSQL``, ``JS`` -> ``JavaScript``).
    Unknown names are returned cleaned but otherwise unchanged so callers
    can still match skills outside the built-in lexicon.  Empty/None -> ``""``.
    """
    if name is None:
        return ""
    cleaned = re.sub(r"\s+", " ", str(name)).strip().strip("•-*·\t ")
    cleaned = cleaned.strip(".,;:")
    return SKILL_ALIASES.get(_skill_key_transform(cleaned), cleaned)


def canonical_skill_key(name: object) -> str:
    """Separator/case-insensitive comparison key for any skill phrase."""
    if name is None:
        return ""
    cleaned = re.sub(r"\s+", " ", str(name)).strip()
    known = SKILL_ALIASES.get(_skill_key_transform(cleaned))
    if known is not None:
        return _skill_key_transform(known)
    return _skill_key_transform(cleaned)


def is_known_skill(name: object) -> bool:
    """True if ``name`` resolves to a built-in lexicon canonical."""
    if name is None:
        return False
    return _skill_key_transform(str(name)) in SKILL_ALIASES


def find_skill_occurrences(text: str) -> list[dict]:
    """All non-overlapping lexicon skill occurrences in ``text``.

    Returns dicts ``{"skill", "key", "alias", "text", "start", "end"}``
    sorted by position.  Overlapping candidates (``React`` inside
    ``React Native``) resolve to the longer match at the same start, so a
    phrase is never double-counted as two skills.
    """
    if not text:
        return []
    candidates: list[tuple[int, int, str, str]] = []  # start, end, canonical, alias
    for entry in _ENTRIES:
        for alias, pattern in entry.patterns:
            for match in pattern.finditer(text):
                candidates.append((match.start(), match.end(), entry.canonical, alias))
    candidates.sort(key=lambda c: (c[0], -(c[1] - c[0]), c[2]))
    accepted: list[dict] = []
    occupied_end = -1
    for start, end, canonical, alias in candidates:
        if start < occupied_end:
            continue
        occupied_end = end
        accepted.append(
            {
                "skill": canonical,
                "key": _skill_key_transform(canonical),
                "alias": alias,
                "text": text[start:end],
                "start": start,
                "end": end,
            }
        )
    return accepted


def find_skills_in_text(text: str) -> list[str]:
    """Canonical lexicon skills found in ``text``, in first-appearance order."""
    seen: list[str] = []
    seen_keys: set[str] = set()
    for occ in find_skill_occurrences(text):
        if occ["key"] not in seen_keys:
            seen_keys.add(occ["key"])
            seen.append(occ["skill"])
    return seen


def _unknown_phrase_pattern(phrase: str) -> "re.Pattern[str]":
    parts: list[str] = []
    for ch in phrase.strip():
        if ch.isspace():
            parts.append(r"\s+")
        elif ch in "/-_":
            parts.append(r"[\s/\-_]+")
        else:
            parts.append(re.escape(ch))
    return re.compile(r"(?<![A-Za-z0-9])" + "".join(parts) + r"(?![A-Za-z0-9])", re.IGNORECASE)


def find_skill_match(text: str, skill: object) -> dict | None:
    """First boundary-aware match of ``skill`` (any alias) in ``text``.

    Works for lexicon skills (all aliases searched) and for unknown skill
    phrases (the phrase itself, separator-flexible).  This is the shared
    matching primitive used by ``resume_analyzer`` so both sides of a
    comparison normalise identically.  Returns ``None`` when absent.
    """
    if not text or skill is None:
        return None
    skill_str = re.sub(r"\s+", " ", str(skill)).strip()
    if not skill_str:
        return None
    entry = _ENTRY_BY_KEY.get(canonical_skill_key(skill_str))
    if entry is not None:
        best: dict | None = None
        for alias, pattern in entry.patterns:
            match = pattern.search(text)
            if match and (best is None or match.start() < best["start"]):
                best = {
                    "skill": entry.canonical,
                    "key": entry.key,
                    "alias": alias,
                    "text": match.group(0),
                    "start": match.start(),
                    "end": match.end(),
                }
        return best
    match = _unknown_phrase_pattern(skill_str).search(text)
    if not match:
        return None
    return {
        "skill": normalize_skill_name(skill_str),
        "key": canonical_skill_key(skill_str),
        "alias": skill_str,
        "text": match.group(0),
        "start": match.start(),
        "end": match.end(),
    }


def text_contains_skill(text: str, skill: object) -> bool:
    """True if ``skill`` (alias-normalised) appears in ``text``."""
    return find_skill_match(text, skill) is not None


# ---------------------------------------------------------------------------
# Plain-text extraction (Task 03 contract: extracted text in, never bytes)
# ---------------------------------------------------------------------------

def extract_text_from_plaintext(data: object) -> str:
    """Return text from ``str``/plain-text ``bytes``/``None``.

    ``bytes`` are decoded as UTF-8 (BOM-tolerant).  Raw PDF/DOCX bytes are
    *rejected* with ``ValueError``: extracting text from files is the
    document-engineer's Task 03 utility; callers must pass its output here.
    """
    if data is None:
        return ""
    if isinstance(data, (bytes, bytearray)):
        raw = bytes(data)
        if raw.lstrip().startswith(b"%PDF-") or raw.startswith(b"PK\x03\x04"):
            raise ValueError(
                "JD file bytes (PDF/DOCX) must be converted to text by the "
                "Task 03 text-extraction utility before parse_jd is called; "
                "jd_parser accepts extracted text only."
            )
        text = raw.decode("utf-8-sig", errors="replace")
    elif isinstance(data, str):
        text = data
    else:
        raise TypeError(f"extract_text_from_plaintext expects str, bytes or None, got {type(data).__name__}")
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")


# ---------------------------------------------------------------------------
# Heading / section segmentation
# ---------------------------------------------------------------------------

# Normalised heading -> section kind.  Kinds drive both skill classification
# (qualifications/preferred_qualifications/responsibilities/experience all
# default to required unless a preferred cue overrides; preferred kinds
# default to preferred) and bullet collection (responsibilities bullets ->
# responsibilities; qualifications + preferred_qualifications bullets ->
# qualifications).
_HEADING_KINDS: dict[str, str] = {
    "required skills": "required",
    "required technical skills": "required",
    "technical skills required": "required",
    "skills required": "required",
    "required": "required",
    "required experience": "required",
    "must have skills": "required",
    "must-have skills": "required",
    "must have": "required",
    "essential skills": "required",
    "core skills": "required",
    "key skills": "required",
    "skills": "required",
    "technical skills": "required",
    "skills and qualifications": "required",
    "preferred skills": "preferred",
    "preferred technical skills": "preferred",
    "nice to have skills": "preferred",
    "nice-to-have skills": "preferred",
    "nice to have": "preferred",
    "nice-to-have": "preferred",
    "preferred": "preferred",
    "preferred experience": "preferred",
    "ideal skills": "preferred",
    "bonus skills": "preferred",
    "desirable skills": "preferred",
    "good to have": "preferred",
    "additional skills": "preferred",
    "preferred qualifications": "preferred_qualifications",
    "qualifications": "qualifications",
    "educational qualifications": "qualifications",
    "qualification requirements": "qualifications",
    "minimum qualifications": "qualifications",
    "education": "qualifications",
    "education and experience": "qualifications",
    "experience and qualifications": "qualifications",
    "qualifications and experience": "qualifications",
    "what we're looking for": "qualifications",
    "what we are looking for": "qualifications",
    "what you bring": "qualifications",
    "candidate qualifications": "qualifications",
    "requirements": "qualifications",
    "job requirements": "qualifications",
    "minimum requirements": "qualifications",
    "responsibilities": "responsibilities",
    "key responsibilities": "responsibilities",
    "job responsibilities": "responsibilities",
    "role responsibilities": "responsibilities",
    "your responsibilities": "responsibilities",
    "main responsibilities": "responsibilities",
    "responsibilities and duties": "responsibilities",
    "duties": "responsibilities",
    "job duties": "responsibilities",
    "main duties": "responsibilities",
    "what you'll do": "responsibilities",
    "what you will do": "responsibilities",
    "what you will be doing": "responsibilities",
    "about the role": "responsibilities",
    "the role": "responsibilities",
    "your role": "responsibilities",
    "role overview": "responsibilities",
    "position summary": "responsibilities",
    "job summary": "responsibilities",
    "about the job": "responsibilities",
    "what the role involves": "responsibilities",
    "experience": "experience",
    "experience requirements": "experience",
    "relevant experience": "experience",
    "work experience": "experience",
    "professional experience": "experience",
    "about us": "other",
    "about the company": "other",
    "company overview": "other",
    "benefits": "other",
    "perks": "other",
    "compensation": "other",
    "salary": "other",
    "how to apply": "other",
    "equal opportunity": "other",
    "why join us": "other",
    "what we offer": "other",
    "our offer": "other",
    "location": "other",
    "about the team": "other",
    "the team": "other",
    "overview": "other",
}

_MARKDOWN_HEADING_RE = re.compile(r"^#{1,6}\s+(.*)$")
_BULLET_RE = re.compile(r"^\s*(?:[-*•·▪◦]|\d{1,3}[.)])\s+(.*)$")


def _normalise_heading(candidate: str) -> str:
    normalised = candidate.strip().lower().replace("’", "'").replace("&", " and ")
    normalised = re.sub(r"\s+", " ", normalised).strip(" .:;")
    return normalised


def _strip_bullet(line: str) -> tuple[bool, str]:
    match = _BULLET_RE.match(line)
    if match:
        return True, match.group(1).strip()
    stripped = line.strip()
    if stripped[:1] in ("-", "*", "•") and len(stripped) > 1:
        return True, stripped[1:].strip()
    return False, stripped


def _detect_heading(line: str) -> tuple[str, str] | None:
    """Return ``(section_kind, remainder)`` if ``line`` is a heading."""
    _, content = _strip_bullet(line)
    markdown = _MARKDOWN_HEADING_RE.match(content)
    is_markdown = markdown is not None
    if is_markdown:
        content = markdown.group(1).strip()

    # "Known heading: remainder on the same line"
    if ":" in content:
        prefix, remainder = content.split(":", 1)
        kind = _HEADING_KINDS.get(_normalise_heading(prefix))
        if kind is not None and len(prefix.strip()) <= 70:
            return kind, remainder.strip()

    normalised = _normalise_heading(content)
    if normalised in _HEADING_KINDS:
        return _HEADING_KINDS[normalised], ""

    # Unknown short colon-terminated or markdown heading: end the current
    # section rather than letting its lines inherit the previous section.
    if is_markdown and len(content) <= 80:
        return "other", ""
    if content.rstrip().endswith(":") and len(content) <= 70 and len(content.split()) <= 8:
        remainder = content.split(":", 1)[1].strip() if ":" in content else ""
        return "other", remainder
    return None


# Cue phrases for inline required/preferred classification (same-line scope).
_PREFERRED_CUES = (
    "nice-to-have", "nice to have", "preferred", "a plus", "plus if",
    "bonus", "helpful", "desirable", "would be great", "good to have",
    "preference for", "ideally",
)
_REQUIRED_CUES = (
    "required", "must have", "must-have", "mandatory", "essential",
    "minimum", "proficient in", "strong knowledge", "proven experience",
    "experience with", "expertise in", "deep knowledge", "hands-on experience",
    "hands on experience",
)

_PREFERRED_KINDS = frozenset({"preferred", "preferred_qualifications"})


def _classify_occurrence(line_lower: str, kind: str) -> str:
    """Classify one skill occurrence as ``required`` or ``preferred``.

    Precedence (documented heuristic): an explicit preferred cue on the
    line wins first (``"... is a plus"`` inside a required section still
    counts as preferred), then an explicit required cue, then the section
    kind, then the default (required) for preamble/prose/responsibilities.
    """
    if any(cue in line_lower for cue in _PREFERRED_CUES):
        return "preferred"
    if any(cue in line_lower for cue in _REQUIRED_CUES):
        return "required"
    if kind in _PREFERRED_KINDS:
        return "preferred"
    return "required"


# ---------------------------------------------------------------------------
# Title heuristic
# ---------------------------------------------------------------------------

_TITLE_WORDS_RE = re.compile(
    r"\b(engineer|developer|scientist|analyst|manager|designer|consultant|"
    r"architect|intern|lead|specialist|administrator|programmer|researcher|"
    r"technologist|recruiter|marketer|writer|editor|support)\b",
    re.IGNORECASE,
)
_TITLE_LABEL_RE = re.compile(
    r"^\s*(?:job\s+title|position\s+title|position|role|title)\s*[:\-]\s*(.+?)\s*$",
    re.IGNORECASE,
)
_TITLE_BAD_STARTS = (
    "we ", "our ", "join ", "apply", "looking ", "the company", "in this",
    "this ", "you will", "responsibilities", "qualifications",
)
_TITLE_SUFFIXES = frozenset(
    {"remote", "hybrid", "onsite", "on-site", "full-time", "full time",
     "part-time", "part time", "contract", "internship", "temporary"}
)


def _clean_title(value: str) -> str | None:
    cleaned = value.strip().strip("#").strip()
    cleaned = cleaned.split("|")[0].strip()
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" :-")
    if not cleaned:
        return None
    # "Data Analyst - Remote" -> "Data Analyst" (known suffix only)
    if " - " in cleaned:
        head, _, tail = cleaned.rpartition(" - ")
        if tail.strip().lower() in _TITLE_SUFFIXES and head.strip():
            cleaned = head.strip()
    return cleaned or None


def _extract_title(lines: list[str], explicit_title: str | None) -> str | None:
    if explicit_title and explicit_title.strip():
        return _clean_title(explicit_title)

    nonempty = [ln for ln in lines[:12] if ln.strip()]
    # 1) Explicit "Title: ..." style label
    for line in nonempty:
        labelled = _TITLE_LABEL_RE.match(line.strip())
        if labelled and len(labelled.group(1).split()) <= 9:
            candidate = _clean_title(labelled.group(1))
            if candidate:
                return candidate

    def looks_like_title(raw: str) -> bool:
        _, content = _strip_bullet(raw)
        candidate = content.strip().rstrip(":").strip()
        if not candidate or len(candidate) > 70 or len(candidate.split()) > 9:
            return False
        if candidate.endswith(".") or candidate.endswith("!"):
            return False
        lowered = candidate.lower()
        if lowered.startswith(_TITLE_BAD_STARTS):
            return False
        if _normalise_heading(candidate) in _HEADING_KINDS:
            return False
        if lowered in ("job description", "about us", "about the role", "responsibilities"):
            return False
        if _TITLE_WORDS_RE.search(candidate):
            return True
        words = candidate.split()
        capitalised = sum(1 for w in words if w[:1].isupper())
        return capitalised / max(len(words), 1) >= 0.6

    # 2) First plausible title line
    for line in nonempty[:6]:
        if looks_like_title(line):
            return _clean_title(_strip_bullet(line)[1])
    # 3) Any early line containing a role word, even if not title-cased
    for line in nonempty[:5]:
        _, content = _strip_bullet(line)
        candidate = content.strip().rstrip(":").strip()
        if (
            candidate
            and not candidate.endswith(".")
            and len(candidate.split()) <= 9
            and len(candidate) <= 70
            and _TITLE_WORDS_RE.search(candidate)
            and not candidate.lower().startswith(_TITLE_BAD_STARTS)
            and _normalise_heading(candidate) not in _HEADING_KINDS
        ):
            return _clean_title(candidate)
    return None


# ---------------------------------------------------------------------------
# Experience requirements
# ---------------------------------------------------------------------------

_WORD_NUMBERS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}
_YEAR_RANGE_RE = re.compile(
    r"\b(\d{1,2})\s*(?:-|–|—|to)\s*(\d{1,2})\s*(?:years?|yrs?)\b", re.IGNORECASE
)
_YEAR_PLAIN_RE = re.compile(r"\b(\d{1,2})(\+)?\s*(?:years?|yrs?)\b", re.IGNORECASE)
_YEAR_WORD_RE = re.compile(
    r"\b(one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:years?|yrs?)\b", re.IGNORECASE
)
_LEVEL_RE = re.compile(
    r"\b(entry[- ]level|mid[- ]level|senior[- ]level|junior[- ]level|"
    r"senior|junior|staff|principal|fresher)\b",
    re.IGNORECASE,
)
_NO_EXPERIENCE_RE = re.compile(
    r"\b(no experience (?:is )?required|experience not required|freshers? welcome)\b",
    re.IGNORECASE,
)


def _segment_around(line: str, start: int, end: int) -> str:
    """Sentence/clause segment of ``line`` containing ``[start, end)``."""
    bounds = [m.start() for m in re.finditer(r"[.;]", line)]
    seg_start = 0
    seg_end = len(line)
    for bound in bounds:
        if bound < start:
            seg_start = bound + 1
        elif bound >= end:
            seg_end = bound
            break
    segment = re.sub(r"\s+", " ", line[seg_start:seg_end]).strip(" ,")
    if len(segment) > 160:
        lo = max(seg_start, start - 70)
        hi = min(seg_end, end + 70)
        segment = ("…" if lo > seg_start else "") + re.sub(r"\s+", " ", line[lo:hi]).strip() + ("…" if hi < seg_end else "")
    return segment.strip()


def _extract_experience_requirement(
    line_infos: list[dict], title: str | None
) -> str | None:
    snippets: list[str] = []
    seen: set[str] = set()

    def add(snippet: str) -> None:
        cleaned = snippet.strip().strip("-*•· ")
        key = cleaned.lower()
        if cleaned and key not in seen:
            seen.add(key)
            snippets.append(cleaned)

    for info in line_infos:
        text = info["search_text"]
        if not text.strip():
            continue
        matched = _YEAR_RANGE_RE.search(text) or _YEAR_PLAIN_RE.search(text) or _YEAR_WORD_RE.search(text)
        if matched:
            add(_segment_around(text, matched.start(), matched.end()))
            continue
        no_exp = _NO_EXPERIENCE_RE.search(text)
        if no_exp and (info["kind"] == "experience" or "experience" in text.lower()):
            add(_segment_around(text, no_exp.start(), no_exp.end()))

    if not snippets:
        # Level fallback: only from an experience-section line (or a line
        # talking about experience/level), to avoid copying a title word.
        for info in line_infos:
            text = info["search_text"]
            lowered = text.lower()
            if info["kind"] == "experience" or "experience" in lowered or " level" in lowered:
                level = _LEVEL_RE.search(text)
                if level:
                    add(_segment_around(text, level.start(), level.end()))
                    break

    if not snippets and title:
        level = _LEVEL_RE.search(title)
        if level:
            phrase = level.group(1)
            add(phrase if "-" in phrase or " " in phrase else f"{phrase} level")

    if not snippets:
        return None
    return "; ".join(snippets[:3])


# ---------------------------------------------------------------------------
# Keywords: normalised lexicon hits + capitalised tech phrases
# ---------------------------------------------------------------------------

_KEYWORD_STOP_PHRASES = frozenset(
    {
        "job description", "about us", "about the company", "about the role",
        "responsibilities", "key responsibilities", "qualifications",
        "required skills", "preferred skills", "technical skills",
        "experience requirements", "what you will do", "what you'll do",
        "equal opportunity", "equal opportunity employer", "join our team",
        "our team", "the team", "job summary", "position summary",
        "required qualifications", "preferred qualifications",
    }
)
_KEYWORD_GENERIC_WORDS = frozenset(
    {"engineer", "manager", "team", "role", "position", "job", "company",
     "experience", "skills", "requirements", "developer", "analyst", "lead"}
)
# Capitalised phrases starting with a common sentence-initial verb are
# usually prose ("Build ML models", "Work With Data"), not tech phrases.
_KEYWORD_SENTENCE_START_WORDS = frozenset(
    {"build", "builds", "develop", "develops", "design", "designs", "create",
     "creates", "work", "working", "responsible", "ensure", "collaborate",
     "use", "using", "provide", "provides", "lead", "drive", "partner",
     "help", "join", "write", "writes", "implement", "manage", "deliver",
     "support", "maintain", "improve", "analyse", "analyze", "troubleshoot",
     "stakeholders"}
)
_CAPITALISED_PHRASE_RE = re.compile(r"\b[A-Z][A-Za-z0-9]*(?:\s+[A-Z][A-Za-z0-9]*){1,3}\b")
_ACRONYM_SLASH_RE = re.compile(r"\b[A-Z]{2,}(?:/[A-Z]{2,})+\b")
_TECH_TOKEN_RE = re.compile(r"\b[A-Z][A-Za-z0-9]*(?:[.#+\-][A-Za-z0-9+#]*){1,2}\b")

MAX_KEYWORDS = 50


def _capitalised_phrases(text: str) -> list[str]:
    found: list[tuple[int, str]] = []
    for pattern in (_CAPITALISED_PHRASE_RE, _ACRONYM_SLASH_RE, _TECH_TOKEN_RE):
        for match in pattern.finditer(text):
            found.append((match.start(), match.group(0)))
    found.sort(key=lambda item: (item[0], -len(item[1])))
    phrases: list[str] = []
    seen: set[str] = set()
    occupied_end = -1
    for start, phrase in found:
        if start < occupied_end:
            continue
        occupied_end = start + len(phrase)
        key = phrase.lower()
        if key not in seen:
            seen.add(key)
            phrases.append(phrase)
    return phrases


def _extract_keywords(
    line_infos: list[dict], lexicon_skills_in_order: list[str], title: str | None
) -> list[str]:
    keywords: list[str] = []
    seen_keys: set[str] = set()

    def add_keyword(value: str) -> None:
        key = canonical_skill_key(value)
        if key and key not in seen_keys:
            seen_keys.add(key)
            keywords.append(value)

    for skill in lexicon_skills_in_order:
        add_keyword(skill)

    title_key = canonical_skill_key(title) if title else ""
    for info in line_infos:
        for phrase in _capitalised_phrases(info["search_text"]):
            if len(keywords) >= MAX_KEYWORDS:
                return keywords
            lowered = phrase.lower()
            if lowered in _KEYWORD_STOP_PHRASES:
                continue
            if title_key and canonical_skill_key(phrase) == title_key:
                continue
            if is_known_skill(phrase):
                continue  # already present as its canonical lexicon form
            words = re.findall(r"[A-Za-z]+", phrase.lower())
            if words and all(word in _KEYWORD_GENERIC_WORDS for word in words):
                continue
            if words and words[0] in _KEYWORD_SENTENCE_START_WORDS:
                continue
            add_keyword(phrase)
    return keywords[:MAX_KEYWORDS]


# ---------------------------------------------------------------------------
# Bullet collection for responsibilities / qualifications
# ---------------------------------------------------------------------------

def _dedup_preserve(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        key = item.lower()
        if item and key not in seen:
            seen.add(key)
            out.append(item)
    return out


def _collect_bullets(line_infos: list[dict], kinds: frozenset[str]) -> list[str]:
    items: list[str] = []
    for info in line_infos:
        if info["kind"] not in kinds:
            continue
        text = info["search_text"].strip()
        if not text:
            continue
        if info["is_bullet"] or info["is_heading_remainder"] or not items:
            _, content = _strip_bullet(text)
            cleaned = re.sub(r"\s+", " ", content).strip()
            if cleaned:
                items.append(cleaned)
        elif info["indented"] or text[:1].islower():
            # Wrapped continuation of the previous bullet (common in
            # extracted PDF/DOCX text): fold into the previous item.
            items[-1] = re.sub(r"\s+", " ", f"{items[-1]} {text}").strip()
        else:
            items.append(re.sub(r"\s+", " ", text).strip())
    return _dedup_preserve(items)


# ---------------------------------------------------------------------------
# Main entry points
# ---------------------------------------------------------------------------

def _build_line_infos(text: str) -> list[dict]:
    infos: list[dict] = []
    current_kind = "other"
    for raw_line in text.split("\n"):
        heading = _detect_heading(raw_line)
        if heading is not None:
            kind, remainder = heading
            current_kind = kind
            is_bullet, _ = _strip_bullet(raw_line)
            infos.append(
                {
                    "kind": kind,
                    "search_text": remainder,
                    "is_bullet": is_bullet,
                    "is_heading_remainder": bool(remainder),
                    "indented": raw_line[:1].isspace() and raw_line[:2].strip() == "",
                    "full_text": raw_line,
                }
            )
            continue
        is_bullet, _ = _strip_bullet(raw_line)
        infos.append(
            {
                "kind": current_kind,
                "search_text": raw_line.strip(),
                "is_bullet": is_bullet,
                "is_heading_remainder": False,
                "indented": bool(raw_line[:1].isspace()),
                "full_text": raw_line,
            }
        )
    return infos


def parse_jd(text: object, title: str | None = None) -> dict:
    """Parse JD text into the ARCHITECTURE.md §5.2 ``ParsedJD`` dict shape.

    Accepts ``str``/plain-text ``bytes``/``None`` (via
    :func:`extract_text_from_plaintext`).  Deterministic and keyless: the
    same input always yields the same dict.
    """
    raw_text = extract_text_from_plaintext(text).strip()
    if not raw_text:
        return {
            "title": _clean_title(title) if title else None,
            "required_skills": [],
            "preferred_skills": [],
            "experience_requirements": None,
            "responsibilities": [],
            "qualifications": [],
            "keywords": [],
            "raw_text": "",
        }

    line_infos = _build_line_infos(raw_text)
    parsed_title = _extract_title(raw_text.split("\n"), title)

    required: list[str] = []
    preferred: list[str] = []
    required_keys: set[str] = set()
    preferred_keys: set[str] = set()
    lexicon_order: list[str] = []

    for info in line_infos:
        search_text = info["search_text"]
        if not search_text.strip():
            continue
        line_lower = info["full_text"].lower()
        for occ in find_skill_occurrences(search_text):
            skill = occ["skill"]
            if skill not in lexicon_order:
                lexicon_order.append(skill)
            classification = _classify_occurrence(line_lower, info["kind"])
            if classification == "preferred":
                if occ["key"] not in required_keys and occ["key"] not in preferred_keys:
                    preferred_keys.add(occ["key"])
                    preferred.append(skill)
            else:
                if occ["key"] not in required_keys:
                    required_keys.add(occ["key"])
                    required.append(skill)
                # A required claim always beats an earlier preferred one.
                if occ["key"] in preferred_keys:
                    preferred_keys.discard(occ["key"])
                    preferred = [s for s in preferred if canonical_skill_key(s) != occ["key"]]

    return {
        "title": parsed_title,
        "required_skills": required,
        "preferred_skills": preferred,
        "experience_requirements": _extract_experience_requirement(line_infos, parsed_title),
        "responsibilities": _collect_bullets(line_infos, frozenset({"responsibilities"})),
        "qualifications": _collect_bullets(
            line_infos, frozenset({"qualifications", "preferred_qualifications"})
        ),
        "keywords": _extract_keywords(line_infos, lexicon_order, parsed_title),
        "raw_text": raw_text,
    }


def _clean_str_list(value: object) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, (list, tuple, set)):
        out: list[str] = []
        for item in value:
            cleaned = re.sub(r"\s+", " ", str(item)).strip()
            if cleaned:
                out.append(cleaned)
        return out
    return []


def _normalise_skill_list(value: object) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    if value is None:
        raw_items: list[object] = []
    elif isinstance(value, (list, tuple, set)):
        raw_items = list(value)
    else:
        raw_items = [value]
    for item in raw_items:
        if isinstance(item, dict):
            item = item.get("name") or item.get("skill") or item.get("title") or ""
        if not isinstance(item, str):
            item = str(item)
        # A single comma-separated string is a list of skills, not one skill.
        for piece in item.split(","):
            display = normalize_skill_name(piece)
            if not display:
                continue
            key = canonical_skill_key(display)
            if key and key not in seen:
                seen.add(key)
                out.append(display)
    return out


def _dict_or_object_to_parsed_jd(obj: object, title: str | None, raw_text_hint: str) -> dict:
    """Build a ParsedJD dict from a mapping/object with JD-ish fields."""

    def get(name: str) -> object:
        if isinstance(obj, dict):
            return obj.get(name)
        return getattr(obj, name, None)

    raw_value = get("raw_text")
    if raw_value is None:
        for alias in ("text", "content", "jd_text", "body", "job_description", "description"):
            raw_value = get(alias)
            if raw_value is not None:
                break
    raw_text = extract_text_from_plaintext(raw_value) if raw_value is not None else raw_text_hint

    explicit_title = title or (get("title") if isinstance(get("title"), str) else None)
    required_present = get("required_skills") is not None
    preferred_present = get("preferred_skills") is not None

    if raw_text.strip() and not (required_present and preferred_present):
        # Fill absent structured fields from a deterministic parse; fields
        # the caller supplied explicitly always win (Task 06 enrichment
        # passes its own required/preferred lists through this path).
        parsed = parse_jd(raw_text, explicit_title)
        if not required_present:
            required = parsed["required_skills"]
        else:
            required = _normalise_skill_list(get("required_skills"))
        if not preferred_present:
            preferred = parsed["preferred_skills"]
        else:
            preferred = _normalise_skill_list(get("preferred_skills"))
        required_keys = {canonical_skill_key(s) for s in required}
        preferred = [s for s in preferred if canonical_skill_key(s) not in required_keys]
        experience_obj = get("experience_requirements")
        if experience_obj is None:
            experience = parsed["experience_requirements"]
        else:
            experience = "; ".join(_clean_str_list(experience_obj)) or None
        responsibilities = _clean_str_list(get("responsibilities")) or parsed["responsibilities"]
        qualifications = _clean_str_list(get("qualifications")) or parsed["qualifications"]
        keywords_obj = get("keywords")
        if keywords_obj is None:
            keywords = parsed["keywords"]
        else:
            keywords = []
            seen_kw: set[str] = set()
            for kw in _clean_str_list(keywords_obj):
                display = normalize_skill_name(kw)
                key = canonical_skill_key(display)
                if key and key not in seen_kw:
                    seen_kw.add(key)
                    keywords.append(display)
        return {
            "title": parsed["title"],
            "required_skills": required,
            "preferred_skills": preferred,
            "experience_requirements": experience,
            "responsibilities": _dedup_preserve(responsibilities),
            "qualifications": _dedup_preserve(qualifications),
            "keywords": keywords,
            "raw_text": raw_text.strip(),
        }

    # No usable raw text: normalise whatever structured fields exist.
    required = _normalise_skill_list(get("required_skills"))
    required_keys = {canonical_skill_key(s) for s in required}
    preferred = [
        s for s in _normalise_skill_list(get("preferred_skills"))
        if canonical_skill_key(s) not in required_keys
    ]
    experience_obj = get("experience_requirements")
    experience = "; ".join(_clean_str_list(experience_obj)) or None
    keywords: list[str] = []
    seen_kw2: set[str] = set()
    for kw in _clean_str_list(get("keywords")):
        display = normalize_skill_name(kw)
        key = canonical_skill_key(display)
        if key and key not in seen_kw2:
            seen_kw2.add(key)
            keywords.append(display)
    return {
        "title": _clean_title(explicit_title) if explicit_title else None,
        "required_skills": required,
        "preferred_skills": preferred,
        "experience_requirements": experience,
        "responsibilities": _dedup_preserve(_clean_str_list(get("responsibilities"))),
        "qualifications": _dedup_preserve(_clean_str_list(get("qualifications"))),
        "keywords": keywords,
        "raw_text": raw_text.strip(),
    }


def extract_jd_from_dict_or_text(obj: object, title: str | None = None) -> dict:
    """Accept a JD as text, plain-text bytes, dict, or text-carrying object.

    This is the Task 03 integration point: whatever the document engine's
    text-extraction utility returns for a JD file (a ``str``, or a
    dict/object with ``text``/``raw_text``) is passed here and normalised to
    the §5.2 ``ParsedJD`` shape.  Dicts that already carry structured
    ``ParsedJD`` fields keep those fields (alias-normalised); absent fields
    are filled deterministically from ``raw_text`` when present.
    """
    if obj is None:
        return parse_jd("", title)
    if isinstance(obj, (str, bytes, bytearray)):
        return parse_jd(obj, title)
    if isinstance(obj, dict) or hasattr(obj, "raw_text") or hasattr(obj, "text"):
        return _dict_or_object_to_parsed_jd(obj, title, "")
    raise TypeError(
        "extract_jd_from_dict_or_text expects str, bytes, dict, or an object "
        f"with text/raw_text attributes; got {type(obj).__name__}"
    )
