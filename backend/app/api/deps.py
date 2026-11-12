"""Overridable dependencies (batch B5)."""
from __future__ import annotations

from app.core.paths import results_dir
from app.services.jobs import JobManager
from app.services.result_store import FileResultStore, ResultStore

_store: ResultStore | None = None
_jobs: JobManager | None = None


def get_store() -> ResultStore:
    global _store
    if _store is None:
        _store = FileResultStore(results_dir() / "analyses")
    return _store


def get_jobs() -> JobManager:
    global _jobs
    if _jobs is None:
        _jobs = JobManager(get_store())
    return _jobs


def set_store(store: ResultStore | None) -> None:
    global _store, _jobs
    if _jobs is not None:
        _jobs.shutdown()
    _store, _jobs = store, None
