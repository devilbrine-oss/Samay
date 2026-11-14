"""SQLAlchemy engine/session management for SAMAY (CONTRACT v1.1 §6).

The database URL is resolved at **call time**, so a redirected ``SAMAY_DATA_ROOT``
or ``SAMAY_DB_URL`` (tests) never hits a cached value.

SQLite specifics
----------------
* ``check_same_thread=False`` — the API runs worker threads and every repository
  call opens its own ``Session``; sessions are never shared between threads.
* ``PRAGMA foreign_keys=ON``, ``journal_mode=WAL`` (readers never block the
  writer), ``busy_timeout=5000`` (bounded wait instead of an instant
  "database is locked").
* In-memory databases get a ``StaticPool`` so every session sees the same
  in-memory schema (tests only).
"""
from __future__ import annotations

import logging
import os
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.paths import get_data_root

logger = logging.getLogger(__name__)

ENV_DB_URL = "SAMAY_DB_URL"
SCHEMA_VERSION = "1"


def get_db_url() -> str:
    """``SAMAY_DB_URL`` if set, else ``sqlite:///<data root>/samay.db`` (resolved now)."""
    raw = os.environ.get(ENV_DB_URL, "").strip()
    if raw:
        return raw
    root = get_data_root()
    root.mkdir(parents=True, exist_ok=True)
    return "sqlite:///" + (root / "samay.db").as_posix()


def _is_sqlite(url: str) -> bool:
    return url.startswith("sqlite")


def _apply_sqlite_pragmas(dbapi_connection, _record) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
        except Exception:  # pragma: no cover - in-memory databases refuse WAL
            logger.debug("WAL not available for this SQLite database")
    finally:
        cursor.close()


class Database:
    """One engine per URL; sessions are short-lived and per-operation."""

    def __init__(self, url: Optional[str] = None) -> None:
        self.url = url or get_db_url()
        kwargs: dict = {"future": True}
        if _is_sqlite(self.url):
            kwargs["connect_args"] = {"check_same_thread": False}
            if ":memory:" in self.url:
                kwargs["poolclass"] = StaticPool
            else:
                path = self.url.split("sqlite:///", 1)[-1]
                if path:
                    Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.engine: Engine = create_engine(self.url, **kwargs)
        if _is_sqlite(self.url):
            event.listen(self.engine, "connect", _apply_sqlite_pragmas)
        self._sessionmaker = sessionmaker(bind=self.engine, expire_on_commit=False, future=True)

    @contextmanager
    def session(self) -> Iterator[Session]:
        """Commit on success, roll back on any exception, always close."""
        session = self._sessionmaker()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def create_all(self) -> None:
        """Create every table (idempotent) and ensure the single ``schema_meta`` row."""
        from app.database.models import Base, SchemaMetaRow

        Base.metadata.create_all(self.engine)
        if _is_sqlite(self.url):
            self._install_audit_triggers()
        with self.session() as session:
            row = session.get(SchemaMetaRow, 1)
            if row is None:
                session.add(SchemaMetaRow(id=1, version=SCHEMA_VERSION))
            elif row.version != SCHEMA_VERSION:
                logger.warning("schema_meta version %s (expected %s)", row.version, SCHEMA_VERSION)

    def _install_audit_triggers(self) -> None:
        """SQLite-level append-only guard (the ORM events only cover the unit of work)."""
        statements = (
            "CREATE TRIGGER IF NOT EXISTS audit_events_no_update BEFORE UPDATE ON audit_events "
            "BEGIN SELECT RAISE(ABORT, 'audit_events is append-only: UPDATE is forbidden'); END",
            "CREATE TRIGGER IF NOT EXISTS audit_events_no_delete BEFORE DELETE ON audit_events "
            "BEGIN SELECT RAISE(ABORT, 'audit_events is append-only: DELETE is forbidden'); END",
        )
        with self.engine.begin() as connection:
            for statement in statements:
                connection.execute(text(statement))

    def schema_version(self) -> Optional[str]:
        with self.session() as session:
            row = session.execute(text("SELECT version FROM schema_meta WHERE id = 1")).scalar_one_or_none()
            return None if row is None else str(row)

    def dispose(self) -> None:
        self.engine.dispose()


_INSTANCES: dict[str, Database] = {}
_INSTANCES_LOCK = threading.Lock()


def get_database(url: Optional[str] = None) -> Database:
    """Lazily created singleton keyed by URL (a changed data root yields a new one)."""
    key = url or get_db_url()
    with _INSTANCES_LOCK:
        db = _INSTANCES.get(key)
        if db is None:
            db = Database(key)
            db.create_all()
            _INSTANCES[key] = db
        return db


def reset_database_singleton() -> None:
    """Drop every cached Database (tests). Disposes engines, deletes nothing on disk."""
    with _INSTANCES_LOCK:
        for db in _INSTANCES.values():
            try:
                db.dispose()
            except Exception:  # pragma: no cover - dispose is best effort
                logger.debug("engine dispose failed", exc_info=True)
        _INSTANCES.clear()
