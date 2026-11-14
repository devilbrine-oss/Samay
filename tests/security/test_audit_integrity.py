"""Audit integrity (batch E7): append-only, complete, hash-verifiable."""
from __future__ import annotations

import hashlib

import pytest
from sqlalchemy import delete, update

from app.database import repositories as repo
from app.database.engine import Database
from app.database.models import AuditEventRow
from app.schemas.platform import AuditEvent
from tests.security.conftest import wav_bytes


def _audit(db: Database) -> list[AuditEvent]:
    with db.session() as session:
        return repo.list_audit(session, limit=500)


def test_update_through_the_orm_is_refused(world):
    from app.api import deps

    deps.get_evidence_service()  # noqa: F841 - ensures the DB exists
    db = deps.get_db()
    with db.session() as session:
        repo.append_audit(session, AuditEvent(
            event_utc=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
            actor="test", action="evidence.intake", object_type="evidence",
            object_id="EV-20261110-100000", details={"a": 1}))
    # (a) the ORM refuses a unit-of-work mutation …
    with pytest.raises(RuntimeError):
        with db.session() as session:
            row = session.query(AuditEventRow).first()
            row.actor = "rewritten"
            session.flush()
    # … and (b) the SQLite trigger refuses a bulk UPDATE that bypasses the ORM.
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        with db.session() as session:
            session.execute(update(AuditEventRow).values(actor="rewritten"))


def test_delete_through_the_orm_is_refused(world):
    from app.api import deps

    db = deps.get_db()
    with db.session() as session:
        repo.append_audit(session, AuditEvent(
            event_utc=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
            actor="test", action="evidence.verify", object_type="evidence",
            object_id="EV-20261110-100001", details={}))
    with pytest.raises(RuntimeError):
        with db.session() as session:
            row = session.query(AuditEventRow).first()
            session.delete(row)
            session.flush()
    from sqlalchemy.exc import IntegrityError

    with pytest.raises(IntegrityError):
        with db.session() as session:
            session.execute(delete(AuditEventRow))


def test_intake_verify_and_report_are_audited(world):
    client, _ = world
    from app.api import deps
    from app.schemas.science import FinalResult

    evidence_id = client.post("/api/evidence/upload", data={"consent_recorded": "true"},
                              files={"file": ("deed.wav", wav_bytes(), "audio/wav")}).json()["evidence_id"]
    client.post(f"/api/evidence/{evidence_id}/verify")

    analysis_id = "AN-20261110-100000"
    deps.get_store().save(analysis_id, "final", FinalResult(
        analysis_id=analysis_id, evidence_id=evidence_id, status="INCONCLUSIVE",
        algorithm_version="test-1.0", limitations=["uncalibrated"]))
    client.post(f"/api/reports/{analysis_id}/regenerate")

    actions = {event.action for event in _audit(deps.get_db())}
    assert {"evidence.intake", "evidence.verify", "report.generated"} <= actions


def test_details_hash_recomputes(world):
    from app.api import deps

    db = deps.get_db()
    events = _audit(db)
    if not events:
        pytest.skip("no audit rows yet")
    from app.database.repositories import canonical_json

    for event in events:
        if event.details_hash:
            recomputed = hashlib.sha256(
                canonical_json(event.details).encode("utf-8")).hexdigest()
            assert recomputed == event.details_hash


def test_transitions_are_audited(world):
    from app.api import deps
    from app.schemas.platform import AnalysisRun

    db = deps.get_db()
    with db.session() as session:
        repo.create_analysis(session, AnalysisRun(
            analysis_id="AN-20261110-101111", state="RECEIVED",
            created_utc=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
            updated_utc=__import__("datetime").datetime.now(__import__("datetime").timezone.utc),
            algorithm_version="test-1.0"))
    from app.services.state_machine import AnalysisStateMachine

    machine = AnalysisStateMachine.resume("AN-20261110-101111", db)
    machine.advance("HASHED", tool="test")
    assert any(e.action == "analysis.transition" for e in _audit(db))
