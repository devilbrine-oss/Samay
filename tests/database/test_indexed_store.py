"""Tests for app.database.indexed_store.IndexedResultStore."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.database import Database
from app.database import repositories as repo
from app.database.indexed_store import IndexedResultStore
from app.schemas.platform import AuditEvent
from app.schemas.science import (
    AudioInfo, FinalResult, JobStatus, MatchCandidate, MatchResult, QualityResult,
)
from app.services.result_store import FileResultStore, InMemoryResultStore

NOW = datetime(2026, 11, 11, 12, 0, tzinfo=timezone.utc)
AN = "AN-20261111-120000-ab12"


@pytest.fixture
def db(tmp_path) -> Database:
    database = Database("sqlite+pysqlite:///" + (tmp_path / "samay.db").as_posix())
    database.create_all()
    yield database
    database.dispose()


def _job(state: str = "pending") -> JobStatus:
    return JobStatus(analysis_id=AN, state=state, stage="queued", progress=0.0, updated_utc=NOW)


def _final() -> FinalResult:
    return FinalResult(analysis_id=AN, evidence_id="EV-20261111-120000-ab12",
                       status="CONSISTENT_WITH_CLAIMED_INTERVAL", algorithm_version="0.1.0",
                       config_hash="e" * 64)


def _match() -> MatchResult:
    return MatchResult(analysis_id=AN, searched=True, algorithm_version="0.1.0", config_hash="f" * 64,
                       candidates=[MatchCandidate(rank=1, lag_s=12.0, correlation=0.8,
                                                  overlap_count=180, valid_fraction=0.95, p_value=0.005)])


def test_delegates_every_result_store_call(tmp_path, db):
    inner = FileResultStore(tmp_path / "analyses")
    store = IndexedResultStore(inner, db)
    store.save(AN, "job", _job())
    assert store.exists(AN, "job")
    assert store.load(AN, "job", JobStatus).analysis_id == AN
    assert store.list_analyses() == [AN]


def test_artifact_rows_carry_the_file_hash(tmp_path, db):
    inner = FileResultStore(tmp_path / "analyses")
    store = IndexedResultStore(inner, db)
    store.save(AN, "job", _job())
    with db.session() as session:
        artifacts = repo.list_artifacts(session, AN)
    assert [a.name for a in artifacts] == ["job"]
    on_disk = inner._path(AN, "job")
    import hashlib

    assert artifacts[0].sha256 == hashlib.sha256(on_disk.read_bytes()).hexdigest()
    assert artifacts[0].size_bytes == on_disk.stat().st_size
    assert "\\" not in artifacts[0].relative_path


def test_a_broken_database_never_breaks_save(tmp_path, monkeypatch):
    inner = FileResultStore(tmp_path / "analyses")

    class Broken:
        def session(self):
            raise RuntimeError("database is on fire")

    store = IndexedResultStore(inner, Broken())
    store.save(AN, "job", _job())  # must not raise
    assert inner.exists(AN, "job")


def test_job_then_final_flow_populates_the_run_and_candidates(tmp_path, db):
    inner = FileResultStore(tmp_path / "analyses")
    store = IndexedResultStore(inner, db)
    store.save(AN, "job", _job("running"))
    store.save(AN, "match", _match())
    store.save(AN, "final", _final())
    with db.session() as session:
        run = repo.get_analysis(session, AN)
        from sqlalchemy import select
        from app.database.models import CandidateMatchRow

        rows = session.execute(select(CandidateMatchRow)).scalars().all()
        audit = repo.list_audit(session, object_id=AN)
    assert run.final_status == "CONSISTENT_WITH_CLAIMED_INTERVAL"
    assert run.executor == "science_examiner"
    assert len(rows) == 1 and rows[0].rank == 1
    assert any(e.action == "analysis.mirrored" for e in audit)


def test_in_memory_store_is_supported(tmp_path, db):
    store = IndexedResultStore(InMemoryResultStore(), db)
    store.save(AN, "job", _job())
    with db.session() as session:
        artifacts = repo.list_artifacts(session, AN)
    assert artifacts and len(artifacts[0].sha256) == 64
    assert artifacts[0].relative_path == f"{AN}/job.json"
