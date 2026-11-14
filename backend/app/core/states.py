"""Examiner state machine definition (CONTRACT v1.1). Pure python.

Mirrors the blueprint state table. TECHNICAL_FAILURE may be entered from ANY non-terminal state.
MATCH_EVALUATION may go to EDIT_REVIEW (usable signal: edit analysis does not depend on the reference)
or directly to REPORT_READY (e.g. reference unavailable and edit analysis skipped).
"""
from __future__ import annotations

from typing import Final

STATES: Final[tuple[str, ...]] = (
    "RECEIVED", "HASHED", "INSPECTED", "REJECTED_FILE", "QUALITY_CHECK", "INSUFFICIENT_SIGNAL",
    "EXTRACTED", "REFERENCE_SEARCH", "MATCH_EVALUATION", "EDIT_REVIEW",
    "REPORT_READY", "CLOSED", "TECHNICAL_FAILURE",
)

ALLOWED_TRANSITIONS: Final[dict[str, frozenset[str]]] = {
    "RECEIVED": frozenset({"HASHED"}),
    "HASHED": frozenset({"INSPECTED"}),
    "INSPECTED": frozenset({"QUALITY_CHECK", "REJECTED_FILE"}),
    "REJECTED_FILE": frozenset({"REPORT_READY"}),
    "QUALITY_CHECK": frozenset({"EXTRACTED", "INSUFFICIENT_SIGNAL"}),
    "INSUFFICIENT_SIGNAL": frozenset({"REPORT_READY"}),
    "EXTRACTED": frozenset({"REFERENCE_SEARCH"}),
    "REFERENCE_SEARCH": frozenset({"MATCH_EVALUATION"}),
    "MATCH_EVALUATION": frozenset({"EDIT_REVIEW", "REPORT_READY"}),
    "EDIT_REVIEW": frozenset({"REPORT_READY"}),
    "REPORT_READY": frozenset({"CLOSED"}),
    "TECHNICAL_FAILURE": frozenset({"REPORT_READY"}),
    "CLOSED": frozenset(),
}
TERMINAL: Final[frozenset[str]] = frozenset({"CLOSED"})


def is_allowed(from_state: str | None, to_state: str) -> bool:
    """None -> RECEIVED is the only legal start. Any non-terminal state may go to TECHNICAL_FAILURE."""
    if to_state not in STATES:
        return False
    if from_state is None:
        return to_state == "RECEIVED"
    if from_state not in STATES or from_state in TERMINAL:
        return False
    if to_state == "TECHNICAL_FAILURE":
        return True
    return to_state in ALLOWED_TRANSITIONS[from_state]
