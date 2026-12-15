"""SQLAlchemy engine/session plumbing (ARCHITECTURE.md §10.1).

The engine is built by the app factory (``backend.main.create_app``) from
``settings.database_url`` and stored on ``app.state``; routes depend on
``get_db`` below. Keeping construction explicit makes temp-DB testing
trivial (QA can point ``DATABASE_URL`` at a throwaway SQLite file, or build
an app with ``Settings(database_url="sqlite:///...")`` overrides).

v1 uses synchronous SQLAlchemy sessions (endpoints are plain ``def`` and run
in FastAPI's threadpool). Note: this deliberately does not import
``sqlalchemy.ext.asyncio`` — see the greenlet/32-bit note in
``requirements.txt``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

from fastapi import Request
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.models.orm_models import Base  # noqa: F401  (re-exported for create_all callers)


def build_engine(database_url: str) -> Engine:
    """Create an Engine for ``database_url`` with SQLite pragmas applied."""
    url = make_url(database_url)
    connect_args: dict = {}
    kwargs: dict = {}
    if url.get_backend_name() == "sqlite":
        connect_args["check_same_thread"] = False
        if url.database in (None, "", ":memory:"):
            # Single shared in-memory connection so create_all + requests
            # see the same throwaway database.
            kwargs["poolclass"] = StaticPool
        else:
            # File DB: make sure the parent directory exists (storage/).
            db_path = Path(url.database)
            if str(db_path.parent) not in ("", "."):
                db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(database_url, connect_args=connect_args, **kwargs)

    if url.get_backend_name() == "sqlite":

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:  # noqa: ANN001
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            if url.database not in (None, "", ":memory:"):
                cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    return engine


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False, class_=Session)


def init_db(engine: Engine) -> None:
    """Create all tables if missing (v1 local-dev schema creation, §10.1).

    Alembic is introduced before the first schema change to any
    non-throwaway database / before PostgreSQL use.
    """
    Base.metadata.create_all(engine)
    _ensure_sqlite_dev_columns(engine)


def _ensure_sqlite_dev_columns(engine: Engine) -> None:
    """Additive dev-DB patch: ``create_all`` never alters existing tables.

    If a pre-02.6/02.7 SQLite dev DB exists, add missing additive columns
    (``documents.parsed_jd_json``, ``resume_versions.working_path``) in
    place (SQLite supports ADD COLUMN). No-op for fresh DBs and for
    PostgreSQL (Alembic will own the first real migration baseline).
    """
    if engine.url.get_backend_name() != "sqlite":
        return
    from sqlalchemy import inspect, text

    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    additions = [
        ("documents", "parsed_jd_json", "JSON"),
        ("resume_versions", "working_path", "VARCHAR(512)"),
    ]
    with engine.begin() as conn:
        for table, column, ddl_type in additions:
            if table not in tables:
                continue
            columns = {col["name"] for col in inspector.get_columns(table)}
            if column not in columns:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl_type}"))


def get_db(request: Request) -> Iterator[Session]:
    """Per-request session dependency (one session per request/operation)."""
    session_factory: sessionmaker[Session] = request.app.state.session_factory
    db = session_factory()
    try:
        yield db
    finally:
        db.close()
