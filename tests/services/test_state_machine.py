"""State machine: legal paths, refusals, persistence and recovery (batch E4-D)."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.core import states
from app.database import repositories as repo
from app.database.engine import Database
from app.schemas.platform import AnalysisRun
from app.services.state_machine import AnalysisStateMachine, IllegalTransition

T0 = datetime(2026, 11, 10, 10, 0, tzinfo=timezone.utc)
HAPPY_PATH = [
    "RECEIVED", "HASHED", "INSPECTED", "QUALITY_CHECK", "EXTRACTED", "REFERENCE_SEARCH",
    "MATCH_EVALUATION", "EDIT_REVIEW", "REPORT_READY", "CLOSED",
]


def _database(tmp_path) -> Database:
    db = Database("sqlite+pysqlite:///" + (tmp_path / "samay.db").as_posix())
    db.create_all()
    return db


def _run(analysis_id: str) -> AnalysisRun:
    return AnalysisRun(analysis_id=analysis_id, created_utc=T0, updated_utc=T0,
                       algorithm_version="test-1.0")


def test_happy_path_reaches_closed() -> None:
    machine = AnalysisStateMachine("AN-state01", clock=lambda: T0)
    for state in HAPPY_PATH:
        machine.advance(state, tool="test")
    assert machine.state == "CLOSED"
    assert [t.to_state for t in machine.history] == HAPPY_PATH
    assert machine.history[0].from_state is None


def test_none_can_only_start_at_received() -> None:
    machine = AnalysisStateMachine("AN-state02", clock=lambda: T0)
    with pytest.raises(IllegalTransition):
        machine.advance("HASHED")
    assert machine.state is None
    assert machine.history == []


def test_illegal_transition_changes_nothing() -> None:
    machine = AnalysisStateMachine("AN-state03", clock=lambda: T0)
    machine.advance("RECEIVED")
    machine.advance("HASHED")
    with pytest.raises(IllegalTransition):
        machine.advance("CLOSED")
    assert machine.state == "HASHED"
    assert len(machine.history) == 2


def test_terminal_state_accepts_nothing() -> None:
    machine = AnalysisStateMachine("AN-state04", clock=lambda: T0)
    for state in HAPPY_PATH:
        machine.advance(state)
    assert not machine.can("REPORT_READY")
    with pytest.raises(IllegalTransition):
        machine.advance("TECHNICAL_FAILURE")


def test_failure_is_legal_from_every_non_terminal_state() -> None:
    for index, state in enumerate(HAPPY_PATH[:-1]):
        machine = AnalysisStateMachine(f"AN-fail{index:02d}", clock=lambda: T0)
        for step in HAPPY_PATH[: index + 1]:
            machine.advance(step)
        machine.advance("TECHNICAL_FAILURE", ok=False, message="boom")
        assert machine.state == "TECHNICAL_FAILURE"
        assert machine.history[-1].ok is False
        assert [t.to_state for t in machine.advance_through("REPORT_READY")] == ["REPORT_READY"]


def test_advance_through_skips_missing_stages() -> None:
    machine = AnalysisStateMachine("AN-skip01", clock=lambda: T0)
    done = machine.advance_through("INSPECTED")
    assert [t.to_state for t in done] == ["RECEIVED", "HASHED", "INSPECTED"]
    skipped = machine.advance_through("REPORT_READY")
    assert [t.to_state for t in skipped] == ["REJECTED_FILE", "REPORT_READY"]
    assert machine.state == "REPORT_READY"


def test_advance_through_rejects_an_unknown_target() -> None:
    machine = AnalysisStateMachine("AN-skip02", clock=lambda: T0)
    machine.advance("RECEIVED")
    with pytest.raises(IllegalTransition):
        machine.advance_through("NOT_A_STATE")
    assert machine.state == "RECEIVED"


def test_history_is_a_copy() -> None:
    machine = AnalysisStateMachine("AN-state05", clock=lambda: T0)
    machine.advance("RECEIVED")
    machine.history.clear()
    assert len(machine.history) == 1


def test_transitions_are_persisted_with_audit(tmp_path) -> None:
    db = _database(tmp_path)
    with db.session() as session:
        repo.create_analysis(session, _run("AN-persist"))
    machine = AnalysisStateMachine.resume("AN-persist", db)
    assert machine.state == "RECEIVED"  # adopted from the run row, no duplicate transition
    for state in HAPPY_PATH[1:]:
        machine.advance(state, tool="test")
    with db.session() as session:
        run = repo.get_analysis(session, "AN-persist")
        audit = repo.list_audit(session, object_id="AN-persist", limit=100)
    assert [t.to_state for t in run.transitions] == HAPPY_PATH[1:]
    assert len([a for a in audit if a.action == "analysis.transition"]) == len(HAPPY_PATH) - 1


def test_illegal_transition_persists_nothing(tmp_path) -> None:
    db = _database(tmp_path)
    with db.session() as session:
        repo.create_analysis(session, _run("AN-persist2"))
    machine = AnalysisStateMachine.resume("AN-persist2", db)
    machine.advance("HASHED")
    with pytest.raises(IllegalTransition):
        machine.advance("CLOSED")
    with db.session() as session:
        transitions = repo.get_analysis(session, "AN-persist2").transitions
    assert [t.to_state for t in transitions] == ["HASHED"]


def test_resume_rebuilds_state_and_history(tmp_path) -> None:
    db = _database(tmp_path)
    with db.session() as session:
        repo.create_analysis(session, _run("AN-resume"))
    machine = AnalysisStateMachine.resume("AN-resume", db)
    for state in ["HASHED", "INSPECTED"]:
        machine.advance(state)
    resumed = AnalysisStateMachine.resume("AN-resume", db)
    assert resumed.state == "INSPECTED"
    assert [t.to_state for t in resumed.history] == ["HASHED", "INSPECTED"]
    resumed.advance("QUALITY_CHECK")
    assert resumed.state == "QUALITY_CHECK"


def test_resume_without_database_is_empty() -> None:
    assert AnalysisStateMachine.resume("AN-resume2", None).state is None


def test_every_state_has_a_transition_table_entry() -> None:
    assert set(states.ALLOWED_TRANSITIONS) == set(states.STATES)
