"""Deterministic examiner — the seam Engineer 01's agent can replace (batch E4-D).

``ScienceExaminer`` runs one examination per submission in a worker thread and
records every step through ``AnalysisStateMachine``. It never decides anything by
itself: the verdict comes from ``science_services.run_examination`` →
``verdict.decide_verdict``.

The runner is deliberately boring: fixed order, no retries, no heuristics. Two
simultaneous runs share nothing but the store and the database (both of which are
thread-safe), so a run cannot influence another run's science.
"""
from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Callable, Optional, Protocol

from app.core.ids import new_analysis_id
from app.core.paths import reference_dir
from app.schemas.api import ExamineRequest
from app.schemas.platform import AnalysisRun, AnalysisStartRequest, AuditEvent
from app.schemas.science import FinalResult, JobStatus, MatchResult, QualityResult
from app.services.result_store import ResultNotFound, ResultStore
from app.services.state_machine import AnalysisStateMachine, IllegalTransition

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.database.engine import Database

logger = logging.getLogger(__name__)

_COMPLETED = {"CONSISTENT_WITH_CLAIMED_INTERVAL", "INCONSISTENT_WITH_CLAIMED_INTERVAL", "EDIT_INDICATORS"}

_STAGE_STATES = {
    "quality_check": "QUALITY_CHECK",
    "extraction": "EXTRACTED",
    "reference": "REFERENCE_SEARCH",
    "reference_search": "MATCH_EVALUATION",
    "edit_review": "EDIT_REVIEW",
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ReferenceResolutionError(ValueError):
    """The reference source is not a session under ``data/reference`` or a path under the root."""

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


def default_pipeline():
    """``science_services.run_examination`` — imported lazily (it pulls in pandas)."""
    from app.services.science_services import run_examination

    return run_examination


def algorithm_version() -> str:
    """The engine version string, or ``"unknown"`` when the science stack is unavailable."""
    try:
        from app.services.science_services import ALGORITHM_VERSION
    except Exception:  # noqa: BLE001 - inspection/CI must not need the audio stack
        return "unknown"
    return str(ALGORITHM_VERSION)


class ExaminerRunner(Protocol):
    """What the API needs from an examiner, deterministic or agentic."""

    def start(self, req: AnalysisStartRequest) -> JobStatus: ...

    def get_run(self, analysis_id: str) -> AnalysisRun: ...


class ScienceExaminer:
    """Default ``ExaminerRunner``: fixed pipeline, full state history, no LLM."""

    def __init__(
        self,
        store: ResultStore,
        db: Optional["Database"],
        evidence,
        *,
        report_hook: Optional[Callable[[str], None]] = None,
        post_hooks: Optional[list[Callable[[str], None]]] = None,
        pipeline: Optional[Callable[..., FinalResult]] = None,
        max_workers: int = 2,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._store = store
        self._db = db
        self._evidence = evidence
        self._report_hook = report_hook
        self._post_hooks = list(post_hooks or [])
        self._pipeline = pipeline
        self._clock = clock
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="samay-examiner")
        self._lock = threading.RLock()

    # -- ExaminerRunner -------------------------------------------------------
    def start(self, req: AnalysisStartRequest) -> JobStatus:
        """Create the run, return immediately (``pending``) and work in the pool."""
        analysis_id = new_analysis_id()
        now = self._clock()
        job = JobStatus(analysis_id=analysis_id, state="pending", stage="queued", progress=0.0,
                        updated_utc=now)
        self._store.save(analysis_id, "job", job)
        self._create_run(analysis_id, req, now)
        self._audit(analysis_id, "analysis.start", {"evidence_id": req.evidence_id,
                                                   "reference_source": req.reference_source})
        self._pool.submit(self._run, analysis_id, req)
        return job

    def get_run(self, analysis_id: str) -> AnalysisRun:
        if self._db is not None:
            from app.database import repositories as repo

            try:
                with self._db.session() as session:
                    return repo.get_analysis(session, analysis_id)
            except KeyError:
                pass
            except Exception:  # noqa: BLE001 - fall back to the artifacts
                logger.warning("could not read run %s from the database", analysis_id, exc_info=True)
        return self._run_from_artifacts(analysis_id)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=True)

    def recover_interrupted(self) -> list[str]:
        """Mark runs left in a non-terminal state by a restart as ``TECHNICAL_FAILURE``."""
        if self._db is None:
            return []
        from app.database import repositories as repo
        from app.core.states import TERMINAL

        recovered: list[str] = []
        open_runs: list[str] = []
        try:
            with self._db.session() as session:
                for run in repo.list_analyses(session, limit=1000):
                    if run.state in TERMINAL:
                        continue
                    if run.state == "REPORT_READY":
                        open_runs.append(run.analysis_id)
                        continue
                    recovered.append(run.analysis_id)
        except Exception:  # noqa: BLE001
            logger.warning("interrupted-run recovery failed", exc_info=True)
            return recovered
        for analysis_id in recovered:
            machine = AnalysisStateMachine.resume(analysis_id, self._db)
            try:
                machine.fail("interrupted by restart", tool="recover_interrupted")
                machine.advance_through("REPORT_READY", tool="recover_interrupted")
            except IllegalTransition:  # pragma: no cover - defensive
                logger.warning("could not fail interrupted run %s", analysis_id)
            final = _failure_final("INTERNAL_ERROR", "interrupted by restart", analysis_id)
            self._store.save(analysis_id, "final", final)
            self._save_job(analysis_id, state="failed", stage="verdict", progress=1.0,
                           final_status="TECHNICAL_FAILURE", message="interrupted by restart")
        for analysis_id in open_runs:
            machine = AnalysisStateMachine.resume(analysis_id, self._db)
            try:
                machine.advance("CLOSED", tool="recover_interrupted")
            except IllegalTransition:  # pragma: no cover - defensive
                logger.warning("could not close %s during recovery", analysis_id)
        return recovered

    # -- run bookkeeping ------------------------------------------------------
    def _create_run(self, analysis_id: str, req: AnalysisStartRequest, now: datetime) -> None:
        if self._db is None:
            return
        from app.database import repositories as repo

        try:
            with self._db.session() as session:
                repo.create_analysis(session, AnalysisRun(
                    analysis_id=analysis_id, evidence_id=req.evidence_id,
                    reference_source=req.reference_source,
                    claimed_interval_utc=req.claimed_interval_utc, state="RECEIVED",
                    created_utc=now, updated_utc=now, algorithm_version=algorithm_version(),
                    executor="science_examiner",
                ))
        except Exception:  # noqa: BLE001 - the run must still produce artifacts
            logger.warning("could not create the analysis row for %s", analysis_id, exc_info=True)

    def _run_from_artifacts(self, analysis_id: str) -> AnalysisRun:
        """Fallback read model when there is no database (tests, standalone mode)."""
        now = self._clock()
        job: Optional[JobStatus] = None
        final: Optional[FinalResult] = None
        request = None
        if self._store.exists(analysis_id, "job"):
            try:
                job = self._store.load(analysis_id, "job", JobStatus)
            except ResultNotFound:  # pragma: no cover
                job = None
        if self._store.exists(analysis_id, "final"):
            try:
                final = self._store.load(analysis_id, "final", FinalResult)
            except ResultNotFound:  # pragma: no cover
                final = None
        if self._store.exists(analysis_id, "request"):
            try:
                request = self._store.load(analysis_id, "request", ExamineRequest)
            except ResultNotFound:  # pragma: no cover
                request = None
        state = "RECEIVED"
        if job is not None:
            state = {"pending": "RECEIVED", "running": "QUALITY_CHECK", "completed": "CLOSED",
                     "inconclusive": "CLOSED", "failed": "TECHNICAL_FAILURE"}.get(job.state, "RECEIVED")
        return AnalysisRun(
            analysis_id=analysis_id,
            evidence_id=getattr(final, "evidence_id", None) or getattr(request, "evidence_id", None),
            reference_source=getattr(request, "reference_source", None),
            claimed_interval_utc=getattr(request, "claimed_interval_utc", None),
            state=state,
            final_status=None if final is None else final.status,
            created_utc=getattr(job, "updated_utc", None) or now,
            updated_utc=getattr(job, "updated_utc", None) or now,
            algorithm_version=algorithm_version(),
            config_hash=getattr(final, "config_hash", None),
            executor="science_examiner",
            transitions=[],
        )

    def _save_job(self, analysis_id: str, **fields) -> JobStatus:
        with self._lock:
            try:
                job = self._store.load(analysis_id, "job", JobStatus)
            except ResultNotFound:
                job = JobStatus(analysis_id=analysis_id, state="pending")
            data = {**job.model_dump(), **fields, "updated_utc": self._clock()}
            updated = JobStatus.model_validate({k: v for k, v in data.items() if k in JobStatus.model_fields})
            self._store.save(analysis_id, "job", updated)
            return updated

    def _audit(self, analysis_id: str, action: str, details: dict) -> None:
        if self._db is None:
            return
        from app.database import repositories as repo

        try:
            with self._db.session() as session:
                repo.append_audit(session, AuditEvent(
                    event_utc=self._clock(), actor="examiner", action=action,
                    object_type="analysis", object_id=analysis_id, details=details,
                ))
        except Exception:  # noqa: BLE001
            logger.warning("could not audit %s for %s", action, analysis_id, exc_info=True)

    # -- one run --------------------------------------------------------------
    def _run(self, analysis_id: str, req: AnalysisStartRequest) -> None:
        # The run row already exists in RECEIVED: adopt it rather than re-emitting the
        # initial transition (which the repository would refuse as a no-op).
        machine = AnalysisStateMachine.resume(analysis_id, self._db)
        try:
            if machine.state is None:
                machine.advance("RECEIVED", tool="examiner.start")
            self._save_job(analysis_id, state="running", stage="hashing", progress=0.02)
            self._execute(analysis_id, req, machine)
        except Exception:  # noqa: BLE001 - the worker must never die
            logger.exception("examination %s crashed", analysis_id)
            try:
                machine.fail("internal error", tool="examiner")
                self._complete(analysis_id, machine, _failure_final(
                    "INTERNAL_ERROR", "internal error", analysis_id, req.evidence_id))
            except Exception:  # noqa: BLE001
                logger.exception("could not record the failure of %s", analysis_id)
                self._save_job(analysis_id, state="failed", stage="verdict", progress=1.0,
                               final_status="TECHNICAL_FAILURE")

    def _execute(self, analysis_id: str, req: AnalysisStartRequest, machine: AnalysisStateMachine) -> None:
        # 1. evidence + integrity -------------------------------------------------
        try:
            manifest = self._evidence.get(req.evidence_id)
        except Exception:  # noqa: BLE001 - EvidenceError: not found
            self._abort(analysis_id, machine, "INVALID_INPUT", "evidence record not found")
            return

        try:
            verified = self._evidence.verify(req.evidence_id)
        except Exception:  # noqa: BLE001
            logger.warning("integrity check failed for %s", req.evidence_id, exc_info=True)
            verified = {"ok": False}
        machine.advance("HASHED", tool="calculate_sha256")
        machine.advance("INSPECTED", tool="inspect_audio")
        if not verified.get("ok"):
            machine.advance("REJECTED_FILE", tool="calculate_sha256", ok=False,
                            message="evidence integrity check failed")
            self._complete(analysis_id, machine, _failure_final(
                "INVALID_INPUT", "evidence integrity check failed", analysis_id, req.evidence_id))
            return

        # 2. reference source -----------------------------------------------------
        try:
            reference_source = self._resolve_reference(req.reference_source)
        except ReferenceResolutionError as exc:
            self._abort(analysis_id, machine, "INVALID_INPUT", exc.message)
            return

        # 3. request + the real pipeline -----------------------------------------
        audio_path = self._evidence.audio_path(req.evidence_id)
        request = ExamineRequest(
            audio_path=str(audio_path), reference_source=reference_source,
            claimed_interval_utc=req.claimed_interval_utc, evidence_id=req.evidence_id,
            source_sha256=manifest.sha256, extraction=req.extraction, reference=req.reference,
            match=req.match, edits=req.edits, verdict=req.verdict,
        )
        self._store.save(analysis_id, "request", request)

        gate = {"failed": False}

        def progress(stage: str, frac: float, msg: Optional[str] = None) -> None:
            self._save_job(analysis_id, stage=stage, progress=float(frac))
            self._advance_for_stage(analysis_id, machine, stage, gate)

        pipeline = self._pipeline or default_pipeline()
        final = pipeline(request, self._store, analysis_id, progress=progress)
        if final.status == "TECHNICAL_FAILURE" and machine.state not in (None, "REPORT_READY", "CLOSED"):
            try:
                machine.fail(final.limitations[0] if final.limitations else "pipeline failure",
                             tool="run_examination")
            except IllegalTransition:  # pragma: no cover - terminal already
                logger.debug("cannot fail %s from %s", analysis_id, machine.state)
        self._complete(analysis_id, machine, final)

    def _advance_for_stage(self, analysis_id: str, machine: AnalysisStateMachine, stage: str,
                          gate: dict) -> None:
        target = _STAGE_STATES.get(stage)
        if target is None:
            return  # "verdict" and unknown stages are handled after the pipeline returns
        try:
            if stage == "extraction":
                quality = self._stored_quality(analysis_id)
                if quality is not None and quality.quality_class != "usable":
                    gate["failed"] = True
                    machine.advance_through("INSUFFICIENT_SIGNAL", tool="assess_signal_quality")
                    return
            if gate["failed"] and target in ("REFERENCE_SEARCH", "MATCH_EVALUATION", "EDIT_REVIEW"):
                return  # no transitions for work that was skipped
            machine.advance_through(target, tool=stage)
        except IllegalTransition:
            logger.warning("stage %s did not advance %s from %s", stage, analysis_id, machine.state)

    def _stored_quality(self, analysis_id: str) -> Optional[QualityResult]:
        try:
            return self._store.load(analysis_id, "quality", QualityResult)
        except ResultNotFound:
            return None
        except Exception:  # noqa: BLE001
            logger.warning("could not read the quality artifact of %s", analysis_id, exc_info=True)
            return None

    def _complete(self, analysis_id: str, machine: AnalysisStateMachine, final: FinalResult) -> None:
        """Persist the verdict, run the hooks, close the state path and the job."""
        self._store.save(analysis_id, "final", final)
        self._finish_run_row(analysis_id, final)
        if machine.state not in ("REPORT_READY", "CLOSED"):
            try:
                machine.advance_through("REPORT_READY", tool="decide")
            except IllegalTransition:
                logger.warning("could not reach REPORT_READY for %s from %s", analysis_id, machine.state)
        if self._report_hook is not None:
            self._run_hook(analysis_id, self._report_hook, "report_hook")
        for hook in self._post_hooks:
            self._run_hook(analysis_id, hook, getattr(hook, "__name__", "post_hook"))
        if machine.state == "REPORT_READY":
            try:
                machine.advance("CLOSED", tool="close")
            except IllegalTransition:  # pragma: no cover
                logger.warning("could not close %s", analysis_id)
        state = ("completed" if final.status in _COMPLETED else
                 "inconclusive" if final.status == "INCONCLUSIVE" else "failed")
        self._save_job(analysis_id, state=state, stage="verdict", progress=1.0,
                       final_status=final.status, message=None)
        self._audit(analysis_id, "analysis.complete", {"final_status": final.status, "job_state": state})

    def _run_hook(self, analysis_id: str, hook: Callable[[str], None], name: str) -> None:
        try:
            hook(analysis_id)
        except Exception:  # noqa: BLE001 - hooks never change the verdict
            logger.exception("hook %s failed for %s", name, analysis_id)
            self._audit(analysis_id, "analysis.hook_failed", {"hook": name})

    def _finish_run_row(self, analysis_id: str, final: FinalResult) -> None:
        if self._db is None:
            return
        from app.database import repositories as repo

        match: Optional[MatchResult] = None
        if self._store.exists(analysis_id, "match"):
            try:
                match = self._store.load(analysis_id, "match", MatchResult)
            except ResultNotFound:  # pragma: no cover
                match = None
        try:
            with self._db.session() as session:
                repo.finish_analysis(session, analysis_id, final, match)
        except Exception:  # noqa: BLE001
            logger.warning("could not record the verdict of %s", analysis_id, exc_info=True)

    def _abort(self, analysis_id: str, machine: AnalysisStateMachine, code: str, message: str) -> None:
        try:
            machine.fail(message, tool="examiner")
        except IllegalTransition:  # pragma: no cover
            logger.warning("cannot fail %s from %s", analysis_id, machine.state)
        self._complete(analysis_id, machine, _failure_final(code, message, analysis_id))

    @staticmethod
    def _resolve_reference(raw: str) -> str:
        """A bare session id resolves under ``data/reference``; anything else must be inside the root."""
        from app.core.ids import is_valid_session_id
        from app.core.paths import get_data_root

        candidate = str(raw or "").strip()
        if not candidate:
            raise ReferenceResolutionError("reference_source is empty")
        if is_valid_session_id(candidate) and "/" not in candidate and "\\" not in candidate:
            folder = reference_dir() / candidate
            if folder.is_dir():
                return str(folder)
            csv = reference_dir() / f"{candidate}.csv"
            if csv.is_file():
                return str(csv)
            raise ReferenceResolutionError(
                f"no reference session {candidate!r} under the data root")
        target = (get_data_root() / candidate).resolve()
        root = get_data_root().resolve()
        if root not in target.parents and target != root:
            raise ReferenceResolutionError("reference source escapes the data root")
        if not target.exists():
            raise ReferenceResolutionError(
                "reference source does not exist inside the data root")
        return str(target)


def _failure_final(code: str, message: str, analysis_id: str,
                   evidence_id: str = "") -> FinalResult:
    """A ``TECHNICAL_FAILURE`` verdict with no quality/match artifacts behind it."""
    return FinalResult(
        analysis_id=analysis_id, evidence_id=evidence_id, status="TECHNICAL_FAILURE",
        limitations=[message], reason_codes=[code],  # type: ignore[list-item]
        algorithm_version=algorithm_version(), created_utc=utcnow(),
    )
