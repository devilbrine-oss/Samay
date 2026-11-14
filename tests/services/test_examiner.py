"""Examiner: state path, job states, hooks, failure handling, recovery (batch E4-D)."""
from __future__ import annotations

import time
from datetime import datetime, timezone

import pytest

from app.database import repositories as repo
from app.database.engine import Database
from app.schemas.platform import AnalysisRun, AnalysisStartRequest, EvidenceManifest
from app.schemas.science import FinalResult, JobStatus, QualityResult
from app.services.examiner import ScienceExaminer
from app.services.result_store import InMemoryResultStore

T0 = datetime(2026, 11, 10, 10, 0, tzinfo=timezone.utc)
EID = "EV-000001-abcdef12"


class FakeEvidence:
    def __init__(self, *, ok: bool = True, missing: bool = False, path=None) -> None:
        self.ok, self.missing, self.path = ok, missing, path

    def get(self, evidence_id: str) -> EvidenceManifest:
        if self.missing:
            raise RuntimeError("EVIDENCE_NOT_FOUND")
        return EvidenceManifest(
            evidence_id=evidence_id, original_filename="deed.wav",
            original_path=f"evidence/{evidence_id}/original.wav",
            working_copy_path=f"evidence/{evidence_id}/working.wav",
            size_bytes=10, sha256="b" * 64, intake_utc=T0,
        )

    def verify(self, evidence_id: str) -> dict:
        return {"ok": self.ok, "sha256_expected": "b" * 64,
                "sha256_actual": "b" * 64 if self.ok else "c" * 64, "checked_utc": T0}

    def audio_path(self, evidence_id: str):
        return self.path


def _request() -> AnalysisStartRequest:
    return AnalysisStartRequest(evidence_id=EID, reference_source=".")


def _final(analysis_id: str, status="CONSISTENT_WITH_CLAIMED_INTERVAL") -> FinalResult:
    return FinalResult(analysis_id=analysis_id, evidence_id=EID, status=status,
                       algorithm_version="test-1.0", limitations=["synthetic test"])


def _quality(analysis_id: str, quality_class="usable") -> QualityResult:
    return QualityResult(quality_class=quality_class, enf_detected=quality_class == "usable",
                         algorithm_version="test-1.0", config_hash="cfg")


def _wait(store: InMemoryResultStore, analysis_id: str, timeout_s: float = 15.0) -> JobStatus:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        job = store.load(analysis_id, "job", JobStatus)
        if job.state in ("completed", "inconclusive", "failed"):
            return job
        time.sleep(0.02)
    raise AssertionError(f"job did not finish: {store.load(analysis_id, 'job', JobStatus)}")


def _pipelines(stages=("quality_check", "extraction", "reference", "reference_search",
                       "edit_review", "verdict"), status="CONSISTENT_WITH_CLAIMED_INTERVAL",
               quality_class="usable"):
    def run(request, store, analysis_id, progress=None):
        store.save(analysis_id, "quality", _quality(analysis_id, quality_class))
        for stage in stages:
            if progress is not None:
                progress(stage, stages.index(stage) / len(stages))
        final = _final(analysis_id, status)
        store.save(analysis_id, "final", final)
        return final

    return run


def _examiner(store, db, evidence, pipeline, **kwargs) -> ScienceExaminer:
    return ScienceExaminer(store, db, evidence, pipeline=pipeline, **kwargs)


def _db(tmp_path) -> Database:
    db = Database("sqlite+pysqlite:///" + (tmp_path / "samay.db").as_posix())
    db.create_all()
    with db.session() as session:
        existing = repo.get_evidence(session, EID)
        if existing is None:
            repo.add_evidence(session, FakeEvidence().get(EID))
    return db


def _transitions(db, analysis_id: str) -> list[str]:
    with db.session() as session:
        return [t.to_state for t in repo.get_analysis(session, analysis_id).transitions]


def test_run_reaches_completed_and_records_the_path(tmp_path) -> None:
    db, store = _db(tmp_path), InMemoryResultStore()
    hooks: list[str] = []
    examiner = _examiner(store, db, FakeEvidence(), _pipelines(), report_hook=hooks.append)
    job = examiner.start(_request())
    done = _wait(store, job.analysis_id)

    assert done.state == "completed"
    assert done.final_status == "CONSISTENT_WITH_CLAIMED_INTERVAL"
    assert store.load(job.analysis_id, "final", FinalResult).status == "CONSISTENT_WITH_CLAIMED_INTERVAL"
    assert hooks == [job.analysis_id]
    assert _transitions(db, job.analysis_id) == [
        "HASHED", "INSPECTED", "QUALITY_CHECK", "EXTRACTED", "REFERENCE_SEARCH",
        "MATCH_EVALUATION", "EDIT_REVIEW", "REPORT_READY", "CLOSED",
    ]
    with db.session() as session:
        run = repo.get_analysis(session, job.analysis_id)
    assert run.state == "CLOSED" and run.final_status == "CONSISTENT_WITH_CLAIMED_INTERVAL"
    assert run.executor == "science_examiner"


def test_run_without_database_still_produces_a_final() -> None:
    store = InMemoryResultStore()
    examiner = _examiner(store, None, FakeEvidence(), _pipelines())
    job = examiner.start(_request())
    assert _wait(store, job.analysis_id).state == "completed"
    assert examiner.get_run(job.analysis_id).final_status == "CONSISTENT_WITH_CLAIMED_INTERVAL"


def test_insufficient_signal_short_circuits_to_report_ready(tmp_path) -> None:
    db, store = _db(tmp_path), InMemoryResultStore()
    examiner = _examiner(store, db, FakeEvidence(), _pipelines(
        stages=("quality_check", "extraction", "verdict"), status="INCONCLUSIVE",
        quality_class="unusable"))
    job = examiner.start(_request())
    done = _wait(store, job.analysis_id)

    assert done.state == "inconclusive"
    assert "INSUFFICIENT_SIGNAL" in _transitions(db, job.analysis_id)
    assert "REFERENCE_SEARCH" not in _transitions(db, job.analysis_id)


def test_hook_failures_never_change_the_verdict(tmp_path) -> None:
    def boom(analysis_id: str) -> None:
        raise RuntimeError("report generator exploded")

    db, store = _db(tmp_path), InMemoryResultStore()
    examiner = _examiner(store, db, FakeEvidence(), _pipelines(), report_hook=boom,
                         post_hooks=[boom])
    job = examiner.start(_request())
    assert _wait(store, job.analysis_id).state == "completed"
    with db.session() as session:
        audit = repo.list_audit(session, object_id=job.analysis_id, limit=100)
    assert [a.action for a in audit].count("analysis.hook_failed") == 2


def test_missing_evidence_fails_with_invalid_input(tmp_path) -> None:
    db, store = _db(tmp_path), InMemoryResultStore()
    examiner = _examiner(store, db, FakeEvidence(missing=True), _pipelines())
    job = examiner.start(_request())
    done = _wait(store, job.analysis_id)

    assert done.state == "failed"
    final = store.load(job.analysis_id, "final", FinalResult)
    assert final.status == "TECHNICAL_FAILURE"
    assert "INVALID_INPUT" in final.reason_codes
    assert _transitions(db, job.analysis_id)[-2:] == ["REPORT_READY", "CLOSED"]


def test_hash_mismatch_is_rejected_before_any_science(tmp_path) -> None:
    called: list[str] = []

    def spy(request, store, analysis_id, progress=None):  # pragma: no cover - must not run
        called.append(analysis_id)
        return _final(analysis_id)

    db, store = _db(tmp_path), InMemoryResultStore()
    examiner = _examiner(store, db, FakeEvidence(ok=False), spy)
    job = examiner.start(_request())
    assert _wait(store, job.analysis_id).state == "failed"

    assert called == []
    assert _transitions(db, job.analysis_id)[:2] == ["HASHED", "INSPECTED"]
    assert "REJECTED_FILE" in _transitions(db, job.analysis_id)
    assert "QUALITY_CHECK" not in _transitions(db, job.analysis_id)


def test_pipeline_exception_is_caught_and_recorded(tmp_path) -> None:
    def boom(request, store, analysis_id, progress=None):
        raise RuntimeError("engine exploded")

    db, store = _db(tmp_path), InMemoryResultStore()
    examiner = _examiner(store, db, FakeEvidence(), boom)
    job = examiner.start(_request())
    done = _wait(store, job.analysis_id)

    assert done.state == "failed"
    final = store.load(job.analysis_id, "final", FinalResult)
    assert final.status == "TECHNICAL_FAILURE"
    assert "INTERNAL_ERROR" in final.reason_codes
    # the exception text must not leak into the verdict
    assert "engine exploded" not in " ".join(final.limitations)


def test_recover_interrupted_marks_open_runs(tmp_path) -> None:
    db, store = _db(tmp_path), InMemoryResultStore()
    with db.session() as session:
        repo.create_analysis(session, AnalysisRun(
            analysis_id="AN-open0001", evidence_id=EID, state="QUALITY_CHECK",
            created_utc=T0, updated_utc=T0, algorithm_version="test-1.0"))
    examiner = ScienceExaminer(store, db, FakeEvidence())

    assert examiner.recover_interrupted() == ["AN-open0001"]
    job = store.load("AN-open0001", "job", JobStatus)
    assert job.state == "failed" and job.final_status == "TECHNICAL_FAILURE"
    assert store.load("AN-open0001", "final", FinalResult).status == "TECHNICAL_FAILURE"
    assert _transitions(db, "AN-open0001") == ["TECHNICAL_FAILURE", "REPORT_READY"]


def test_recover_interrupted_closes_report_ready_runs(tmp_path) -> None:
    db, store = _db(tmp_path), InMemoryResultStore()
    with db.session() as session:
        repo.create_analysis(session, AnalysisRun(
            analysis_id="AN-open0002", evidence_id=EID, state="REPORT_READY",
            created_utc=T0, updated_utc=T0, algorithm_version="test-1.0"))
    examiner = ScienceExaminer(store, db, FakeEvidence())
    assert examiner.recover_interrupted() == []
    assert _transitions(db, "AN-open0002") == ["CLOSED"]


def test_get_run_of_an_unknown_id_has_no_verdict() -> None:
    examiner = ScienceExaminer(InMemoryResultStore(), None, FakeEvidence())
    run = examiner.get_run("AN-20261110-100009")
    assert run.final_status is None
    assert run.transitions == []
