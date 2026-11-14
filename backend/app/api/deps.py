"""Overridable dependencies (batch E5-Q).

Every service is a lazily built, process-wide singleton so the API and the
examiner share one store, one database and one acquisition controller. Tests
replace them with ``app.dependency_overrides`` or ``reset_all()``.
"""
from __future__ import annotations

import hmac
import logging
import os
import threading
from typing import TYPE_CHECKING, Optional

from fastapi import Header

from app.core.paths import get_data_root, results_dir
from app.services.result_store import FileResultStore, ResultStore

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.acquisition.controller import AcquisitionController
    from app.database.engine import Database
    from app.evidence.service import EvidenceService
    from app.reports.service import ReportService
    from app.services.examiner import ExaminerRunner
    from app.services.jobs import JobManager

logger = logging.getLogger(__name__)

LOCK = threading.RLock()
_store: Optional[ResultStore] = None
_jobs: Optional["JobManager"] = None
_db: Optional["Database"] = None
_evidence: Optional["EvidenceService"] = None
_reports: Optional["ReportService"] = None
_examiner: Optional["ExaminerRunner"] = None
_acquisition: Optional["AcquisitionController"] = None
_examiner_override: Optional["ExaminerRunner"] = None

ENV_TOKEN = "SAMAY_API_TOKEN"
ENV_DISABLE_DB = "SAMAY_DISABLE_DB"


# --------------------------------------------------------------------------- database
def get_db() -> "Database":
    global _db
    with LOCK:
        if _db is None:
            from app.database.engine import get_database

            database = get_database()
            database.create_all()
            _db = database
        return _db


def _db_available() -> bool:
    if os.environ.get(ENV_DISABLE_DB, "").strip() in ("1", "true", "yes"):
        return False
    try:
        get_db()
    except Exception:  # noqa: BLE001 - the engine must run without persistence
        logger.warning("database unavailable; falling back to FileResultStore", exc_info=True)
        return False
    return True


# --------------------------------------------------------------------------- store / jobs
def get_store() -> ResultStore:
    global _store
    with LOCK:
        if _store is None:
            if _db_available():
                from app.database import build_default_store

                _store = build_default_store(get_db())
            else:
                _store = FileResultStore(results_dir() / "analyses")
        return _store


def get_jobs() -> "JobManager":
    global _jobs
    with LOCK:
        if _jobs is None:
            from app.services.jobs import JobManager  # pulls in the audio stack: import lazily

            _jobs = JobManager(get_store())
        return _jobs


def set_store(store: Optional[ResultStore]) -> None:
    global _store, _jobs
    with LOCK:
        if _jobs is not None:
            _jobs.shutdown()
        _store, _jobs = store, None


# --------------------------------------------------------------------------- services
def get_evidence_service() -> "EvidenceService":
    global _evidence
    with LOCK:
        if _evidence is None:
            from app.evidence.service import EvidenceService

            _evidence = EvidenceService(get_db() if _db_available() else None)
        return _evidence


def get_report_service() -> "ReportService":
    global _reports
    with LOCK:
        if _reports is None:
            from app.reports.service import ReportService

            _reports = ReportService(
                get_store(),
                get_db() if _db_available() else None,
                get_evidence_service(),
            )
        return _reports


def _report_hook(analysis_id: str):
    """Attach the advisory first, then build the deterministic report.

    ``ScienceExaminer`` runs ``report_hook`` before its ``post_hooks``, so the
    advisory is attached here (idempotently) to let the report mention it.
    A failing advisory never blocks the report.
    """
    store = get_store()
    try:
        from app.services.ml_advisory import attach_ml_advisory

        attach_ml_advisory(store, analysis_id)
    except Exception:  # noqa: BLE001 - advisory only
        logger.warning("ML advisory failed for %s", analysis_id, exc_info=True)
    return get_report_service().generate(analysis_id)


def get_examiner() -> "ExaminerRunner":
    global _examiner
    with LOCK:
        if _examiner_override is not None:
            return _examiner_override
        if _examiner is None:
            from app.services.examiner import ScienceExaminer

            _examiner = ScienceExaminer(
                get_store(),
                get_db() if _db_available() else None,
                get_evidence_service(),
                report_hook=_report_hook,
            )
        return _examiner


def set_examiner(runner: Optional["ExaminerRunner"]) -> None:
    """Install a different examiner (Engineer 01's agent, or a test double)."""
    global _examiner, _examiner_override
    with LOCK:
        _examiner_override = runner


def get_acquisition() -> "AcquisitionController":
    global _acquisition
    with LOCK:
        if _acquisition is None:
            from app.acquisition.controller import AcquisitionController

            _acquisition = AcquisitionController(get_db() if _db_available() else None)
        return _acquisition


def reset_all() -> None:
    """Drop every singleton (tests). Stops the examiner and the acquisition threads."""
    global _store, _jobs, _db, _evidence, _reports, _examiner, _acquisition, _examiner_override
    with LOCK:
        for runner in (_examiner, _examiner_override):
            shutdown = getattr(runner, "shutdown", None)
            if callable(shutdown):
                try:
                    shutdown()
                except Exception:  # noqa: BLE001
                    logger.debug("examiner shutdown failed", exc_info=True)
        if _acquisition is not None:
            try:
                _acquisition.shutdown()
            except Exception:  # noqa: BLE001
                logger.debug("acquisition shutdown failed", exc_info=True)
        if _jobs is not None:
            _jobs.shutdown()
        _store = _jobs = _db = _evidence = _reports = _acquisition = None
        _examiner = _examiner_override = None
        try:
            from app.database.engine import reset_database_singleton

            reset_database_singleton()
        except Exception:  # noqa: BLE001
            logger.debug("database singleton reset failed", exc_info=True)
        try:
            from app.acquisition.controller import reset_controller

            reset_controller()
        except Exception:  # noqa: BLE001
            logger.debug("controller reset failed", exc_info=True)


# --------------------------------------------------------------------------- auth
def require_token(x_samay_token: Optional[str] = Header(None)) -> None:
    """Enforce ``SAMAY_API_TOKEN`` on mutating routes when it is configured.

    Unset ⇒ no check (local demo). The token is compared in constant time and is
    never logged, echoed or included in an error message.
    """
    expected = os.environ.get(ENV_TOKEN, "")
    if not expected:
        return
    from app.api.errors import ApiError

    if not x_samay_token or not hmac.compare_digest(str(x_samay_token), expected):
        raise ApiError(401, "UNAUTHORIZED", "missing or invalid X-Samay-Token")


def data_root_label() -> str:
    """A display string for the data root (never used to build a path)."""
    return str(get_data_root().name)
