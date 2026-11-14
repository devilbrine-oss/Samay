"""Tests for app.core.states (the examiner state machine)."""
from __future__ import annotations

import typing

import pytest

from app.core import states
from app.schemas.platform import AnalysisStateName


def test_every_state_has_a_transition_entry():
    assert set(states.ALLOWED_TRANSITIONS) == set(states.STATES)


def test_states_match_the_schema_literal():
    assert list(states.STATES) == list(typing.get_args(AnalysisStateName))


def test_only_received_may_start():
    assert states.is_allowed(None, "RECEIVED")
    for other in states.STATES:
        if other != "RECEIVED":
            assert not states.is_allowed(None, other)


def test_happy_path_is_allowed_step_by_step():
    path = ["RECEIVED", "HASHED", "INSPECTED", "QUALITY_CHECK", "EXTRACTED",
            "REFERENCE_SEARCH", "MATCH_EVALUATION", "EDIT_REVIEW", "REPORT_READY", "CLOSED"]
    previous = None
    for state in path:
        assert states.is_allowed(previous, state), (previous, state)
        previous = state


def test_quality_failure_path():
    assert states.is_allowed("QUALITY_CHECK", "INSUFFICIENT_SIGNAL")
    assert states.is_allowed("INSUFFICIENT_SIGNAL", "REPORT_READY")
    assert states.is_allowed("REPORT_READY", "CLOSED")


def test_rejected_file_path():
    assert states.is_allowed("INSPECTED", "REJECTED_FILE")
    assert states.is_allowed("REJECTED_FILE", "REPORT_READY")


@pytest.mark.parametrize("state", [s for s in states.STATES if s not in states.TERMINAL])
def test_technical_failure_is_reachable_from_every_non_terminal_state(state):
    assert states.is_allowed(state, "TECHNICAL_FAILURE")
    assert states.is_allowed("TECHNICAL_FAILURE", "REPORT_READY")


def test_closed_has_no_successors():
    assert states.ALLOWED_TRANSITIONS["CLOSED"] == frozenset()
    for state in states.STATES:
        assert not states.is_allowed("CLOSED", state)


def test_skipping_states_is_rejected():
    assert not states.is_allowed("HASHED", "QUALITY_CHECK")
    assert not states.is_allowed("INSPECTED", "EXTRACTED")
    assert not states.is_allowed("RECEIVED", "CLOSED")


def test_unknown_states_are_rejected():
    assert not states.is_allowed("RECEIVED", "DONE")
    assert not states.is_allowed("NOT_A_STATE", "HASHED")
