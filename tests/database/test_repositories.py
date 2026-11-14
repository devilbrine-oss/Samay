"""Tests for app.database.repositories."""
from __future__ import annotations

import hashlib
import threading
from datetime import datetime, timedelta, timezone

import pytest

from app.database import Database
from app.database import repositories as repo
from app.schemas.platform import (
    AnalysisRun, ArtifactRef, AuditEvent, EvidenceManifest, ReferenceSessionInfo, StateTransition,
)
from app.schemas.science import EditEvent, FinalResult, MatchCandidate, MatchResult

NOW = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)
AN = "AN-20261111-120000-ab12"


@pytest.fixture
def db(tmp_path) -> Database:
    database = Database("sqlite+pysqlite:///" + (tmp_path / "samay.db").as_posix())
    database.create_all()
    yield database
    database.dispose()


def _run(analysis_id: str = AN) -> AnalysisRun:
    return AnalysisRun(analysis_id=analysis_id, created_utc=NOW, updated_utc=NOW, algorithm_version="0.1.0")


def _evidence(evidence_id: str = "EV-20261111-120000-ab12", sha: str = "a" * 64) -> EvidenceManifest:
    return EvidenceManifest(evidence_id=evidence_id, original_filename="a.wav",
                            original_path=f"evidence/{evidence_id}/original/a.wav",
                            working_copy_path=f"evidence/{evidence_id}/working/a.wav",
                            size_bytes=10, sha256=sha, intake_utc=NOW, consent_recorded=True)


def _final(status: str = "INCONCLUSIVE") -> FinalResult:
    return FinalResult(analysis_id=AN, evidence_id="EV-20261111-120000-ab12", status=status,
                       algorithm_version="0.1.0", config_hash="c" * 64,
                       edit_events=[EditEvent(event_id="E1", time_start_s=1.0, time_end_s=2.0,
                                              detectors=["cusum"], score=1.5)])


def test_evidence_same_sha_twice_keeps_both_rows(db):
    with db.session() as session:
        first = repo.add_evidence(session, _evidence())
        second = repo.add_evidence(session, _evidence("EV-20261111-120001-cd34"))
    assert first.duplicate_of is None
    assert second.duplicate_of == first.evidence_id


def test_evidence_datetimes_stay_timezone_aware(db):
    with db.session() as session:
        repo.add_evidence(session, _evidence())
        stored = repo.get_evidence(session, "EV-20261111-120000-ab12")
    assert stored.intake_utc.tzinfo is not None
    assert stored.intake_utc == NOW


def test_transitions_are_recorded_in_order(db):
    with db.session() as session:
        repo.create_analysis(session, _run())
        for offset, state in enumerate(["HASHED", "INSPECTED", "QUALITY_CHECK"]):
            repo.record_transition(session, StateTransition(analysis_id=AN, to_state=state,
                                                            at_utc=NOW + timedelta(seconds=offset)))
    with db.session() as session:
        run = repo.get_analysis(session, AN)
    assert run.state == "QUALITY_CHECK"
    assert [t.to_state for t in run.transitions] == ["HASHED", "INSPECTED", "QUALITY_CHECK"]
    assert [t.from_state for t in run.transitions] == ["RECEIVED", "HASHED", "INSPECTED"]


def test_illegal_transition_raises_and_leaves_state_unchanged(db):
    with db.session() as session:
        repo.create_analysis(session, _run())
        with pytest.raises(ValueError):
            repo.record_transition(session, StateTransition(analysis_id=AN, to_state="EXTRACTED", at_utc=NOW))
    with db.session() as session:
        run = repo.get_analysis(session, AN)
    assert run.state == "RECEIVED"
    assert run.transitions == []


def test_key_error_for_unknown_analysis(db):
    with db.session() as session:
        with pytest.raises(KeyError):
            repo.record_transition(session, StateTransition(analysis_id="AN-20260101-000000-0000",
                                                            to_state="HASHED", at_utc=NOW))
        with pytest.raises(KeyError):
            repo.get_analysis(session, "AN-20260101-000000-0000")


def test_finish_analysis_is_idempotent(db):
    match = MatchResult(analysis_id=AN, searched=True, algorithm_version="0.1.0", config_hash="d" * 64,
                        candidates=[MatchCandidate(rank=1, lag_s=0.0, correlation=0.7,
                                                   overlap_count=100, valid_fraction=0.9)])
    with db.session() as session:
        repo.create_analysis(session, _run())
        repo.finish_analysis(session, AN, _final(), match)
        repo.finish_analysis(session, AN, _final(), match)
    from sqlalchemy import select

    from app.database.models import CandidateMatchRow, EditEventRow

    with db.session() as session:
        run = repo.get_analysis(session, AN)
        candidate_rows = session.execute(select(CandidateMatchRow)).scalars().all()
        edit_rows = session.execute(select(EditEventRow)).scalars().all()
    assert run.final_status == "INCONCLUSIVE"
    assert len(candidate_rows) == 1
    assert len(edit_rows) == 1


def test_reference_sessions_and_bulk_blocks(db):
    info = ReferenceSessionInfo(session_id="REF-20261111-120000-ab12", device_id="SAMAY-SIM-01",
                                data_kind="synthetic", path="reference/REF-20261111-120000-ab12",
                                status="closed", created_utc=NOW)
    rows = [{"seq": 0, "sample_index": 0, "n_samples": 10, "flags": 0},
            {"seq": 1, "sample_index": 10, "n_samples": 10, "flags": 0}]
    with db.session() as session:
        repo.upsert_reference_session(session, info)
        assert repo.add_reference_blocks(session, info.session_id, rows) == 2
        assert repo.add_reference_blocks(session, info.session_id, rows) == 0  # duplicates ignored
    with db.session() as session:
        stored = repo.get_reference_session(session, info.session_id)
    assert stored is not None and stored.data_kind == "synthetic"


def test_audit_is_append_only_and_hash_is_canonical(db):
    with db.session() as session:
        repo.append_audit(session, AuditEvent(event_utc=NOW, actor="api", action="evidence.intake",
                                              object_type="evidence", object_id="EV-1",
                                              details={"b": 2, "a": 1}))
        repo.append_audit(session, AuditEvent(event_utc=NOW, actor="api", action="evidence.verify",
                                              object_type="evidence", object_id="EV-1",
                                              details={"a": 1, "b": 2}))
    with db.session() as session:
        events = repo.list_audit(session, object_id="EV-1")
    assert len(events) == 2
    assert events[0].details_hash == events[1].details_hash
    expected = hashlib.sha256(b'{"a":1,"b":2}').hexdigest()
    assert events[0].details_hash == expected


def test_audit_update_and_delete_are_refused(db):
    """Two independent guards: the ORM mapper events and SQLite triggers."""
    from sqlalchemy import delete, select
    from sqlalchemy.exc import DatabaseError

    from app.database.models import AuditEventRow

    with db.session() as session:
        repo.append_audit(session, AuditEvent(event_utc=NOW, actor="api", action="a",
                                              object_type="t", object_id="x", details={}))
    with pytest.raises(RuntimeError):
        with db.session() as session:
            row = session.execute(select(AuditEventRow)).scalars().one()
            row.actor = "someone else"
            session.flush()
    with pytest.raises(DatabaseError):
        with db.session() as session:
            session.execute(delete(AuditEventRow))
    with db.session() as session:
        assert session.execute(select(AuditEventRow)).scalars().one().actor == "api"


def test_artifacts_are_upserted_per_name(db):
    with db.session() as session:
        repo.create_analysis(session, _run())
        repo.upsert_artifact(session, ArtifactRef(analysis_id=AN, name="final", relative_path="a",
                                                  sha256="1" * 64, size_bytes=1))
        repo.upsert_artifact(session, ArtifactRef(analysis_id=AN, name="final", relative_path="b",
                                                  sha256="2" * 64, size_bytes=2))
        artifacts = repo.list_artifacts(session, AN)
    assert len(artifacts) == 1
    assert artifacts[0].sha256 == "2" * 64


def test_concurrent_writers_do_not_lock(db):
    ids = [f"AN-20261111-1200{i:02d}-ab12" for i in range(8)]

    def worker(analysis_id: str) -> None:
        with db.session() as session:
            repo.create_analysis(session, _run(analysis_id))
        for i in range(25):
            with db.session() as session:
                repo.append_audit(session, AuditEvent(event_utc=NOW, actor="test", action="tick",
                                                      object_type="analysis", object_id=analysis_id,
                                                      details={"i": i}))

    threads = [threading.Thread(target=worker, args=(aid,)) for aid in ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    with db.session() as session:
        assert len(repo.list_audit(session, limit=1000)) == 200
        assert len(repo.list_analyses(session)) == 8
