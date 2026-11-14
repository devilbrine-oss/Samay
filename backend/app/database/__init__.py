"""SAMAY database package (Engineer 02). Public surface of the persistence layer."""
from __future__ import annotations

import logging
from typing import Optional

from app.core.paths import results_dir
from app.database.engine import Database, get_database, get_db_url, reset_database_singleton
from app.database.indexed_store import IndexedResultStore, wrap_store
from app.services.result_store import FileResultStore, ResultStore

logger = logging.getLogger(__name__)

__all__ = [
    "Database", "IndexedResultStore", "build_default_store", "get_database", "get_db_url",
    "reset_database_singleton", "wrap_store",
]


def build_default_store(db: Optional[Database] = None) -> ResultStore:
    """``IndexedResultStore(FileResultStore(results/analyses), database)``.

    Falls back to a plain ``FileResultStore`` when the database cannot be
    opened (logged), so the engine keeps working without persistence.
    """
    inner = FileResultStore(results_dir() / "analyses")
    try:
        database = db or get_database()
        database.create_all()
    except Exception:  # noqa: BLE001 - the engine must still run without a DB
        logger.warning("database unavailable; using FileResultStore only", exc_info=True)
        return inner
    return wrap_store(inner, database)
