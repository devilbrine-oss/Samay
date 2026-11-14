"""``IndexedResultStore`` — a ``ResultStore`` that mirrors metadata into the database (CONTRACT §6).

The JSON artifacts written by the wrapped ``FileResultStore`` stay the **source
of truth**. The database copy is a queryable index (artifacts, analysis state,
candidate matches, edit events) and every mirroring failure is logged and
swallowed: a broken database must never lose a result.
"""
from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from typing import Optional

from pydantic import BaseModel

from app.core.paths import get_data_root
from app.database.engine import Database
from app.database.repositories import (
    append_audit, create_analysis, finish_analysis, get_analysis, replace_candidates,
    utcnow,
)
from app.schemas.platform import AnalysisRun, ArtifactRef, AuditEvent
from app.schemas.science import FinalResult, JobStatus, MatchResult
from app.services.result_store import ResultNotFound, ResultStore

logger = logging.getLogger(__name__)

_JOB_STATE_TO_ANALYSIS_STATE = {
    "pending": "RECEIVED",
    "running": "QUALITY_CHECK",
    "completed": "CLOSED",
    "inconclusive": "CLOSED",
    "failed": "TECHNICAL_FAILURE",
}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class IndexedResultStore:
    """Delegates every call to ``inner`` and mirrors metadata into the DB (best effort)."""

    def __init__(self, inner: ResultStore, db: Optional[Database] = None) -> None:
        self._inner = inner
        self._db = db

    # -- ResultStore protocol -------------------------------------------------
    def save(self, analysis_id: str, name: str, model: BaseModel) -> None:
        self._inner.save(analysis_id, name, model)
        if self._db is None:
            return
        try:
            self._mirror(analysis_id, name, model)
        except Exception:  # noqa: BLE001 - a DB problem must never lose a result
            logger.warning("could not mirror %s/%s into the database", analysis_id, name, exc_info=True)

    def load(self, analysis_id: str, name: str, model_cls):
        return self._inner.load(analysis_id, name, model_cls)

    def exists(self, analysis_id: str, name: str) -> bool:
        return self._inner.exists(analysis_id, name)

    def list_analyses(self) -> list[str]:
        return self._inner.list_analyses()

    # -- mirroring ------------------------------------------------------------
    def _relative(self, analysis_id: str, name: str) -> str:
        path = getattr(self._inner, "_path", None)
        candidate = None
        if callable(path):
            try:
                candidate = Path(path(analysis_id, name))
            except Exception:  # noqa: BLE001 - fall back to the canonical relative path
                candidate = None
        if candidate is not None and candidate.is_file():
            try:
                return candidate.resolve().relative_to(get_data_root()).as_posix()
            except ValueError:
                pass
        return f"{analysis_id}/{name}.json"

    def _artifact(self, analysis_id: str, name: str, model: BaseModel) -> ArtifactRef:
        get_path = getattr(self._inner, "_path", None)
        file_path = None
        if callable(get_path):
            try:
                file_path = Path(get_path(analysis_id, name))
            except Exception:  # noqa: BLE001
                file_path = None
        if file_path is not None and file_path.is_file():
            sha, size = _sha256_file(file_path), file_path.stat().st_size
        else:  # in-memory stores: hash the serialised model
            blob = model.model_dump_json().encode("utf-8")
            sha, size = hashlib.sha256(blob).hexdigest(), len(blob)
        return ArtifactRef(analysis_id=analysis_id, name=name, relative_path=self._relative(analysis_id, name),
                           sha256=sha, size_bytes=size, artifact_type="json", created_utc=utcnow())

    def _mirror(self, analysis_id: str, name: str, model: BaseModel) -> None:
        from app.database import repositories as repo

        assert self._db is not None
        with self._db.session() as session:
            self._ensure_run(session, analysis_id)
            repo.upsert_artifact(session, self._artifact(analysis_id, name, model))
            if name == "match":
                replace_candidates(session, analysis_id, model)  # type: ignore[arg-type]
            elif name == "final":
                match = None
                if self._inner.exists(analysis_id, "match"):
                    match = self._inner.load(analysis_id, "match", MatchResult)
                finish_analysis(session, analysis_id, model, match)  # type: ignore[arg-type]
                append_audit(session, AuditEvent(
                    event_utc=utcnow(), actor="system", action="analysis.artifact",
                    object_type="analysis", object_id=analysis_id,
                    details={"name": name, "final_status": getattr(model, "status", None)},
                ))

    def _ensure_run(self, session, analysis_id: str) -> None:
        from app.database import repositories as repo

        try:
            get_analysis(session, analysis_id)
            return
        except KeyError:
            pass
        job: Optional[JobStatus] = None
        if self._inner.exists(analysis_id, "job"):
            try:
                job = self._inner.load(analysis_id, "job", JobStatus)
            except ResultNotFound:  # pragma: no cover - race with another writer
                job = None
        now = utcnow()
        create_analysis(session, AnalysisRun(
            analysis_id=analysis_id,
            state=_JOB_STATE_TO_ANALYSIS_STATE.get(getattr(job, "state", "pending"), "RECEIVED"),
            final_status=getattr(job, "final_status", None),
            created_utc=getattr(job, "updated_utc", None) or now,
            updated_utc=getattr(job, "updated_utc", None) or now,
            algorithm_version="0.1.0",
            executor="science_examiner",
        ))
        append_audit(session, AuditEvent(
            event_utc=now, actor="system", action="analysis.mirrored",
            object_type="analysis", object_id=analysis_id, details={"source": "result_store"},
        ))


def wrap_store(inner: ResultStore, db: Optional[Database]) -> IndexedResultStore:
    """Convenience constructor used by ``build_default_store`` and tests."""
    return IndexedResultStore(inner, db)
