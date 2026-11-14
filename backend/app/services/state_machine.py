"""Analysis state machine used by the examiner (batch E4-D).

The 13 states and their legal transitions live in ``app.core.states`` — this
module only *applies* them and persists the history. An illegal transition raises
``IllegalTransition`` and changes nothing, locally or in the database.

A database failure while persisting a transition is logged and swallowed: losing
an audit row must not abort an examination that is otherwise producing evidence.
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Callable, Optional

from app.core import states
from app.schemas.platform import AnalysisStateName, AuditEvent, StateTransition

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.database.engine import Database

logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class IllegalTransition(ValueError):
    """The requested state change is not in ``ALLOWED_TRANSITIONS``."""


@dataclass
class AnalysisStateMachine:
    """Tracks one analysis through ``app.core.states`` and persists every step."""

    analysis_id: str
    db: Optional["Database"] = None
    clock: Callable[[], datetime] = utcnow
    actor: str = "examiner"

    def __post_init__(self) -> None:
        self._state: Optional[AnalysisStateName] = None
        self._history: list[StateTransition] = []
        self._lock = threading.RLock()

    # -- state ----------------------------------------------------------------
    @property
    def state(self) -> Optional[AnalysisStateName]:
        with self._lock:
            return self._state

    @property
    def history(self) -> list[StateTransition]:
        with self._lock:
            return list(self._history)

    def can(self, to_state: str) -> bool:
        return states.is_allowed(self.state, to_state)

    # -- transitions ----------------------------------------------------------
    def advance(
        self,
        to_state: str,
        *,
        tool: Optional[str] = None,
        message: Optional[str] = None,
        ok: bool = True,
        duration_ms: Optional[float] = None,
    ) -> StateTransition:
        """Move to ``to_state`` or raise ``IllegalTransition`` (nothing is persisted)."""
        with self._lock:
            current = self._state
            if not states.is_allowed(current, to_state):
                raise IllegalTransition(f"illegal transition {current} -> {to_state}")
            transition = StateTransition(
                analysis_id=self.analysis_id,
                from_state=current,  # type: ignore[arg-type]
                to_state=to_state,  # type: ignore[arg-type]
                at_utc=self.clock(),
                tool=tool,
                duration_ms=duration_ms,
                ok=ok,
                message=message,
            )
            self._persist(transition)
            self._state = transition.to_state
            self._history.append(transition)
            return transition

    def _persist(self, transition: StateTransition) -> None:
        if self.db is None:
            return
        from app.database import repositories as repo

        try:
            with self.db.session() as session:
                repo.record_transition(session, transition)
                repo.append_audit(session, AuditEvent(
                    event_utc=transition.at_utc, actor=self.actor, action="analysis.transition",
                    object_type="analysis", object_id=self.analysis_id,
                    details={"from_state": transition.from_state, "to_state": transition.to_state,
                             "tool": transition.tool, "ok": transition.ok,
                             "message": transition.message},
                ))
        except Exception:  # noqa: BLE001 - persistence must never abort the run
            logger.warning("could not persist transition %s -> %s for %s",
                           transition.from_state, transition.to_state, self.analysis_id, exc_info=True)

    def fail(self, message: str, *, tool: Optional[str] = None) -> None:
        """Move to ``TECHNICAL_FAILURE`` (legal from any non-terminal state)."""
        if self._state is not None and self._state in states.TERMINAL:
            logger.debug("cannot fail %s: already terminal (%s)", self.analysis_id, self._state)
            return
        self.advance("TECHNICAL_FAILURE", tool=tool, message=message, ok=False)

    def advance_through(self, target: str, *, tool: Optional[str] = None) -> list[StateTransition]:
        """Perform only legal single steps until ``target`` is reached.

        Missing intermediate callbacks therefore never produce an invented or
        illegal history: steps that were skipped simply do not appear.
        """
        done: list[StateTransition] = []
        while self.state != target:
            path = self._shortest_path(self.state, target)
            if not path:
                raise IllegalTransition(f"no legal path {self.state} -> {target}")
            done.append(self.advance(path[0], tool=tool))
        return done

    @staticmethod
    def _shortest_path(start: Optional[str], target: str) -> list[str]:
        from collections import deque

        prefix: list[str] = []
        if start is None:
            if target == "RECEIVED":
                return ["RECEIVED"]
            prefix, start = ["RECEIVED"], "RECEIVED"
        queue: deque[tuple[str, list[str]]] = deque([(start, [])])
        seen: set[str] = set()
        while queue:
            node, path = queue.popleft()
            for nxt in sorted(states.ALLOWED_TRANSITIONS.get(node, frozenset())):
                if nxt == "TECHNICAL_FAILURE":
                    continue  # never route a normal step through failure
                if nxt == target:
                    return [*prefix, *path, nxt]
                if nxt not in seen:
                    seen.add(nxt)
                    queue.append((nxt, [*path, nxt]))
        return []

    # -- recovery -------------------------------------------------------------
    @classmethod
    def resume(cls, analysis_id: str, db: Optional["Database"]) -> "AnalysisStateMachine":
        """Rebuild the machine (state + history) from the database."""
        machine = cls(analysis_id=analysis_id, db=db)
        if db is None:
            return machine
        from app.database import repositories as repo

        try:
            with db.session() as session:
                run = repo.get_analysis(session, analysis_id)
        except Exception:  # noqa: BLE001 - a missing row is an empty machine
            logger.warning("could not resume analysis %s", analysis_id, exc_info=True)
            return machine
        with machine._lock:  # noqa: SLF001 - the class owns its own lock
            machine._history = list(run.transitions)
            machine._state = run.transitions[-1].to_state if run.transitions else (
                run.state if run.state == "RECEIVED" else run.state
            )
        return machine
