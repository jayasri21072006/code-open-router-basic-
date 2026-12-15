"""Application settings, loaded from the environment and project ``.env``.

No secrets are hardcoded here. The Gemini key (if any) lives solely in the
server-side environment (``.env``, git-ignored) and is never exposed to the
frontend; the health endpoint reports only whether it is configured.

``.env`` loading (Task 02.5): at import time this module loads
``<project-root>/.env`` via python-dotenv with ``override=False`` — real
environment variables always win over ``.env`` values, and ``.env`` values
never override them. If python-dotenv is unavailable, a tiny stdlib parser
(``KEY=VALUE`` lines, no expansion, existing env wins) is used instead.
Values are never printed or logged.

Project-relative paths (the default SQLite DB and ``storage/``) are resolved
from this file's location, so the DB location does not depend on the
directory the server happens to be launched from (ARCHITECTURE.md §10.1).
"""

from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STORAGE_DIR = PROJECT_ROOT / "storage"
UPLOADS_DIR = STORAGE_DIR / "uploads"
GENERATED_DIR = STORAGE_DIR / "generated"

_DEFAULT_DATABASE_URL = f"sqlite:///{(STORAGE_DIR / 'app.db').as_posix()}"


def _parse_env_file_stdlib(path: Path) -> None:
    """Fallback ``.env`` parser (used only if python-dotenv is missing).

    Handles ``KEY=VALUE`` lines, blank lines and ``#`` comments; surrounding
    single/double quotes on the value are stripped. Existing environment
    variables always win (``setdefault`` semantics via explicit check).
    """
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, _, value = stripped.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def load_project_dotenv() -> None:
    """Load ``<project-root>/.env`` without overriding real env vars."""
    env_path = PROJECT_ROOT / ".env"
    if not env_path.is_file():
        return
    try:
        from dotenv import load_dotenv

        load_dotenv(env_path, override=False)
    except ImportError:
        _parse_env_file_stdlib(env_path)


# Load once at import so any later ``Settings()`` construction (and any code
# reading os.environ after importing backend.config / backend.main) sees it.
load_project_dotenv()


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ValueError(f"Environment variable {name} must be an integer, got {raw!r}.") from exc


class Settings:
    """Runtime settings. Construct via ``Settings()`` (env) or with overrides
    (tests / app factory) — see ``backend.main.create_app``."""

    def __init__(
        self,
        database_url: str | None = None,
        frontend_origin: str | None = None,
        max_upload_mb: int | None = None,
        gemini_api_key: str | None = None,
        app_version: str | None = None,
        download_token_ttl_minutes: int | None = None,
        libreoffice_path: str | None = None,
        storage_dir: Path | None = None,
    ) -> None:
        self.database_url = (
            database_url if database_url is not None else os.environ.get("DATABASE_URL") or _DEFAULT_DATABASE_URL
        )
        self.frontend_origin = (
            frontend_origin
            if frontend_origin is not None
            else os.environ.get("FRONTEND_ORIGIN") or "http://localhost:5173"
        )
        self.max_upload_mb = (
            max_upload_mb if max_upload_mb is not None else _env_int("MAX_UPLOAD_MB", 10)
        )
        if gemini_api_key is not None:
            key: str | None = gemini_api_key
        else:
            key = os.environ.get("GEMINI_API_KEY")
        # An empty/blank key means "not configured" (health reports a boolean only).
        self.gemini_api_key = key.strip() if key and key.strip() else None
        self.app_version = app_version if app_version is not None else os.environ.get("APP_VERSION") or "1.0.0"
        self.download_token_ttl_minutes = (
            download_token_ttl_minutes
            if download_token_ttl_minutes is not None
            else _env_int("DOWNLOAD_TOKEN_TTL_MINUTES", 15)
        )
        self.libreoffice_path = (
            libreoffice_path
            if libreoffice_path is not None
            else os.environ.get("LIBREOFFICE_PATH") or None
        )
        self.storage_dir = Path(storage_dir) if storage_dir is not None else STORAGE_DIR

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def uploads_dir(self) -> Path:
        return self.storage_dir / "uploads"

    @property
    def generated_dir(self) -> Path:
        return self.storage_dir / "generated"

    @property
    def gemini_configured(self) -> bool:
        return self.gemini_api_key is not None


def get_settings() -> Settings:
    """Default settings from the environment (used by ``backend.main:app``)."""
    return Settings()
