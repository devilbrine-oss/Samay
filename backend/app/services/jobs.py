"""Thread-pool job manager (batch B5). Workers never kill the pool."""
from __future__ import annotations

import logging
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from app.schemas.science import JobStatus
from app.schemas.api import ExamineRequest
from app.services import science_services as ss
from app.services.result_store import ResultNotFound, ResultStore

logger = logging.getLogger(__name__)

_COMPLETED = {
    "CONSISTENT_WITH_CLAIMED_INTERVAL",
    "INCONSISTENT_WITH_CLAIMED_INTERVAL",
    "EDIT_INDICATORS",
}


class JobManager:
    def __init__(self, store: ResultStore, max_workers: int = 2):
        self._store = store
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="samay-job")
        self._lock = threading.Lock()

    def _now(self) -> datetime:
        return datetime.now(timezone.utc)

    def _save_job(self, job: JobStatus) -> None:
        with self._lock:
            self._store.save(job.analysis_id, "job", job)

    def _update(self, analysis_id: str, **fields) -> JobStatus:
        with self._lock:
            job = self._store.load(analysis_id, "job", JobStatus)
            data = {**job.model_dump(), **fields, "updated_utc": self._now()}
            job = JobStatus.model_validate({k: v for k, v in data.items() if k in JobStatus.model_fields})
            self._store.save(analysis_id, "job", job)
            return job

    def submit_examination(self, req: ExamineRequest) -> JobStatus:
        analysis_id = "AN-" + secrets.token_hex(4)
        self._store.save(analysis_id, "request", req)
        job = JobStatus.model_validate({k: v for k, v in {
            "analysis_id": analysis_id, "state": "pending", "stage": "queued", "progress": 0.0,
            "final_status": None, "error": None, "created_utc": self._now(), "updated_utc": self._now(),
        }.items() if k in JobStatus.model_fields})
        self._save_job(job)
        self._pool.submit(self._run, analysis_id, req)
        return job

    def _run(self, analysis_id: str, req: ExamineRequest) -> None:
        try:
            self._update(analysis_id, state="running", stage="quality_check")

            def progress(stage: str, frac: float, msg: str | None) -> None:
                self._update(analysis_id, stage=stage, progress=float(frac))

            final = ss.run_examination(req, self._store, analysis_id, progress=progress)
            self._store.save(analysis_id, "final", final)  # idempotent; never lose a result
            try:  # batch E6-Q: advisory only, and it must never change the job state
                from app.services.ml_advisory import attach_ml_advisory

                attach_ml_advisory(self._store, analysis_id)
            except Exception:  # noqa: BLE001
                logger.warning("could not attach the ML advisory to %s", analysis_id, exc_info=True)
            status = final.status
            state = "completed" if status in _COMPLETED else "inconclusive" if status == "INCONCLUSIVE" else "failed"
            self._update(analysis_id, state=state, stage="verdict", progress=1.0, final_status=status)
        except Exception as exc:  # noqa: BLE001 - pool must survive
            logger.exception("job worker crashed")
            final = ss._make_failure_final("INTERNAL_ERROR", "internal error", {}, analysis_id)
            self._store.save(analysis_id, "final", final)
            self._update(analysis_id, state="failed", stage="verdict", progress=1.0,
                         final_status="TECHNICAL_FAILURE", error="internal error")

    def get(self, analysis_id: str) -> JobStatus:
        try:
            return self._store.load(analysis_id, "job", JobStatus)
        except ResultNotFound as exc:
            raise KeyError(analysis_id) from exc

    def shutdown(self) -> None:
        self._pool.shutdown(wait=True)
