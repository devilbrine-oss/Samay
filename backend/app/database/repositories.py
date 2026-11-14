"""Repository functions: one function per operation, taking a ``Session`` (CONTRACT §6).

Every function returns **Pydantic models**, never ORM rows, so callers cannot
accidentally mutate persisted state. Each call is independent and thread-safe:
the API runs worker threads and each repository call uses its own ``Session``
(see ``app.database.engine.Database.session``).

Legal-transition enforcement lives here (``record_transition``) *and* in the
examiner's state machine — the database refuses an illegal state history even if
a caller bypasses the state machine.
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import states
from app.database.models import (
    AnalysisRunRow, ArtifactRow, AuditEventRow, CandidateMatchRow, DeviceRow,
    EditEventRow, EvidenceFileRow, ReferenceBlockRow, ReferenceSessionRow, StateTransitionRow,
)
from app.schemas.platform import (
    AnalysisRun, ArtifactRef, AuditEvent, EvidenceManifest, ReferenceSessionInfo, StateTransition,
)
from app.schemas.science import FinalResult, MatchResult

logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    """Timezone-aware UTC now (never naive)."""
    return datetime.now(timezone.utc)


def canonical_json(payload: Any) -> str:
    """Canonical JSON: sorted keys, no whitespace, UTF-8 safe (stable hashing)."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------- devices
def upsert_device(
    session: Session,
    device_id: str,
    *,
    firmware_version: Optional[str] = None,
    data_kind: str = "measured",
    last_seen_utc: Optional[datetime] = None,
) -> dict[str, Any]:
    """Insert or update a device row; returns the stored fields."""
    row = session.get(DeviceRow, device_id)
    if row is None:
        row = DeviceRow(device_id=device_id, firmware_version=firmware_version,
                        data_kind=data_kind, last_seen_utc=last_seen_utc)
        session.add(row)
    else:
        if firmware_version is not None:
            row.firmware_version = firmware_version
        if data_kind:
            row.data_kind = data_kind
        if last_seen_utc is not None:
            row.last_seen_utc = last_seen_utc
    session.flush()
    return {"device_id": row.device_id, "firmware_version": row.firmware_version,
            "data_kind": row.data_kind, "last_seen_utc": row.last_seen_utc}


# --------------------------------------------------------------------------- evidence
def _evidence_from_row(row: EvidenceFileRow) -> EvidenceManifest:
    try:
        payload = json.loads(row.manifest_json or "{}")
    except ValueError:  # pragma: no cover - a corrupted row must not break listing
        logger.warning("evidence %s has unparsable manifest_json; rebuilding from columns", row.evidence_id)
        payload = {}
    payload.update({
        "evidence_id": row.evidence_id,
        "sha256": payload.get("sha256") or row.sha256,
        "size_bytes": payload.get("size_bytes", row.size_bytes),
        "status": row.status,
        "data_kind": row.data_kind,
        "intake_utc": payload.get("intake_utc") or row.intake_utc or utcnow(),
        "original_filename": payload.get("original_filename") or row.original_filename or "audio",
        "original_path": payload.get("original_path") or row.original_path or "",
        "working_copy_path": payload.get("working_copy_path", row.working_copy_path),
        "consent_recorded": payload.get("consent_recorded", row.consent_recorded),
        "source": payload.get("source") or row.source or "upload",
    })
    return EvidenceManifest.model_validate(payload)


def add_evidence(session: Session, manifest: EvidenceManifest) -> EvidenceManifest:
    """Store one evidence record; a repeated ``sha256`` is kept with ``duplicate_of`` set."""
    if session.get(EvidenceFileRow, manifest.evidence_id) is not None:
        raise ValueError(f"evidence_id already exists: {manifest.evidence_id}")
    duplicate_of = manifest.duplicate_of
    if duplicate_of is None:
        earlier = session.execute(
            select(EvidenceFileRow.evidence_id)
            .where(EvidenceFileRow.sha256 == manifest.sha256)
            .where(EvidenceFileRow.evidence_id != manifest.evidence_id)
            .order_by(EvidenceFileRow.intake_utc)
            .limit(1)
        ).scalar_one_or_none()
        duplicate_of = earlier
    stored = manifest.model_copy(update={"duplicate_of": duplicate_of})
    session.add(EvidenceFileRow(
        evidence_id=stored.evidence_id,
        sha256=stored.sha256,
        original_filename=stored.original_filename,
        original_path=stored.original_path,
        working_copy_path=stored.working_copy_path,
        size_bytes=stored.size_bytes,
        codec=stored.codec,
        sample_rate_hz=stored.sample_rate_hz,
        n_channels=stored.n_channels,
        duration_s=stored.duration_s,
        intake_utc=stored.intake_utc,
        source=stored.source,
        consent_recorded=stored.consent_recorded,
        data_kind=stored.data_kind,
        status=stored.status,
        manifest_json=stored.model_dump_json(),
    ))
    session.flush()
    return stored


def get_evidence(session: Session, evidence_id: str) -> Optional[EvidenceManifest]:
    row = session.get(EvidenceFileRow, evidence_id)
    return None if row is None else _evidence_from_row(row)


def list_evidence(session: Session, limit: int = 100, offset: int = 0) -> list[EvidenceManifest]:
    rows = session.execute(
        select(EvidenceFileRow).order_by(EvidenceFileRow.intake_utc.desc(), EvidenceFileRow.evidence_id)
        .limit(max(0, limit)).offset(max(0, offset))
    ).scalars().all()
    return [_evidence_from_row(r) for r in rows]


def set_evidence_status(session: Session, evidence_id: str, status: str) -> EvidenceManifest:
    row = session.get(EvidenceFileRow, evidence_id)
    if row is None:
        raise KeyError(evidence_id)
    row.status = status
    payload = _evidence_from_row(row)
    row.manifest_json = payload.model_copy(update={"status": status}).model_dump_json()
    session.flush()
    return payload.model_copy(update={"status": status})


# --------------------------------------------------------------------------- analysis runs
def _analysis_from_row(row: AnalysisRunRow, transitions: list[StateTransition]) -> AnalysisRun:
    return AnalysisRun(
        analysis_id=row.analysis_id,
        evidence_id=row.evidence_id,
        reference_source=row.reference_source,
        claimed_interval_utc=(
            None if row.claimed_start_utc is None or row.claimed_end_utc is None
            else (row.claimed_start_utc, row.claimed_end_utc)
        ),
        state=row.state,
        final_status=row.final_status,
        created_utc=row.created_utc or utcnow(),
        updated_utc=row.updated_utc or row.created_utc or utcnow(),
        algorithm_version=row.algorithm_version or "0.1.0",
        config_hash=row.config_hash,
        error=row.error,
        executor=row.executor,
        transitions=transitions,
    )


def _transitions_for(session: Session, analysis_id: str) -> list[StateTransition]:
    rows = session.execute(
        select(StateTransitionRow)
        .where(StateTransitionRow.analysis_id == analysis_id)
        .order_by(StateTransitionRow.at_utc, StateTransitionRow.id)
    ).scalars().all()
    return [StateTransition(
        analysis_id=r.analysis_id, from_state=r.from_state, to_state=r.to_state, at_utc=r.at_utc,
        tool=r.tool, duration_ms=r.duration_ms, ok=bool(r.ok), message=r.message,
    ) for r in rows]


def create_analysis(session: Session, run: AnalysisRun) -> AnalysisRun:
    """Insert the run row (and any transitions already in ``run``). Idempotent on re-insert."""
    row = session.get(AnalysisRunRow, run.analysis_id)
    if row is None:
        claimed = run.claimed_interval_utc
        session.add(AnalysisRunRow(
            analysis_id=run.analysis_id,
            evidence_id=run.evidence_id,
            reference_source=run.reference_source,
            claimed_start_utc=None if claimed is None else claimed[0],
            claimed_end_utc=None if claimed is None else claimed[1],
            state=run.state,
            final_status=run.final_status,
            created_utc=run.created_utc,
            updated_utc=run.updated_utc,
            algorithm_version=run.algorithm_version,
            config_hash=run.config_hash,
            error=run.error,
            executor=run.executor,
        ))
        for t in run.transitions:
            session.add(StateTransitionRow(
                analysis_id=t.analysis_id, from_state=t.from_state, to_state=t.to_state,
                at_utc=t.at_utc, tool=t.tool, duration_ms=t.duration_ms, ok=t.ok, message=t.message,
            ))
        session.flush()
    return get_analysis(session, run.analysis_id)


def get_analysis(session: Session, analysis_id: str) -> AnalysisRun:
    row = session.get(AnalysisRunRow, analysis_id)
    if row is None:
        raise KeyError(analysis_id)
    return _analysis_from_row(row, _transitions_for(session, analysis_id))


def list_analyses(session: Session, limit: int = 100, offset: int = 0) -> list[AnalysisRun]:
    rows = session.execute(
        select(AnalysisRunRow).order_by(AnalysisRunRow.created_utc.desc(), AnalysisRunRow.analysis_id)
        .limit(max(0, limit)).offset(max(0, offset))
    ).scalars().all()
    return [_analysis_from_row(r, []) for r in rows]


def record_transition(session: Session, t: StateTransition) -> StateTransition:
    """Append one transition, validating it against the stored current state.

    Raises:
        KeyError: unknown analysis.
        ValueError: the transition is not allowed from the stored state.
    """
    row = session.get(AnalysisRunRow, t.analysis_id)
    if row is None:
        raise KeyError(t.analysis_id)
    current = row.state
    if t.from_state is not None and t.from_state != current:
        raise ValueError(f"stale transition: caller thinks state is {t.from_state}, database says {current}")
    if not states.is_allowed(current, t.to_state):
        raise ValueError(f"illegal transition {current} -> {t.to_state}")
    stored = t.model_copy(update={"from_state": current})
    session.add(StateTransitionRow(
        analysis_id=stored.analysis_id, from_state=stored.from_state, to_state=stored.to_state,
        at_utc=stored.at_utc, tool=stored.tool, duration_ms=stored.duration_ms,
        ok=stored.ok, message=stored.message,
    ))
    row.state = stored.to_state
    row.updated_utc = stored.at_utc
    session.flush()
    return stored


def finish_analysis(
    session: Session,
    analysis_id: str,
    final: FinalResult,
    match: Optional[MatchResult] = None,
) -> None:
    """Record the verdict and replace candidate/edit rows (idempotent: no duplicates)."""
    row = session.get(AnalysisRunRow, analysis_id)
    if row is None:
        raise KeyError(analysis_id)
    row.final_status = final.status
    row.config_hash = final.config_hash or row.config_hash
    row.updated_utc = utcnow()
    if final.status == "TECHNICAL_FAILURE":
        row.error = (final.limitations or [None])[0]
    session.execute(delete(CandidateMatchRow).where(CandidateMatchRow.analysis_id == analysis_id))
    session.execute(delete(EditEventRow).where(EditEventRow.analysis_id == analysis_id))
    if match is not None:
        for cand in match.candidates:
            session.add(CandidateMatchRow(
                analysis_id=analysis_id, rank=cand.rank, lag_s=cand.lag_s,
                start_utc=cand.start_utc, end_utc=cand.end_utc,
                correlation=cand.correlation, overlap_count=cand.overlap_count,
                valid_fraction=cand.valid_fraction,
                p_value=cand.p_value if cand.rank == 1 else None,
            ))
    for event in final.edit_events:
        session.add(EditEventRow(
            analysis_id=analysis_id, event_id=event.event_id,
            time_start_s=event.time_start_s, time_end_s=event.time_end_s, score=event.score,
            class_hint=event.class_hint, detectors_json=canonical_json(event.detectors),
            review_status=event.review_status,
        ))
    session.flush()


def replace_candidates(session: Session, analysis_id: str, match: MatchResult) -> int:
    """Replace ``candidate_matches`` rows for one analysis (idempotent)."""
    if session.get(AnalysisRunRow, analysis_id) is None:
        raise KeyError(analysis_id)
    session.execute(delete(CandidateMatchRow).where(CandidateMatchRow.analysis_id == analysis_id))
    for cand in match.candidates:
        session.add(CandidateMatchRow(
            analysis_id=analysis_id, rank=cand.rank, lag_s=cand.lag_s,
            start_utc=cand.start_utc, end_utc=cand.end_utc,
            correlation=cand.correlation, overlap_count=cand.overlap_count,
            valid_fraction=cand.valid_fraction,
            p_value=cand.p_value if cand.rank == 1 else None,
        ))
    session.flush()
    return len(match.candidates)


# --------------------------------------------------------------------------- reference sessions
def _reference_from_row(row: ReferenceSessionRow) -> ReferenceSessionInfo:
    return ReferenceSessionInfo(
        session_id=row.session_id, device_id=row.device_id, source_kind=row.source_kind,
        data_kind=row.data_kind, start_utc=row.start_utc, end_utc=row.end_utc,
        n_blocks=row.n_blocks, n_samples=row.n_samples, n_gaps=row.n_gaps,
        fs_nominal_hz=row.fs_nominal_hz, clock_sync_source=row.clock_sync_source,
        clock_uncertainty_ms=row.clock_uncertainty_ms, status=row.status, path=row.path,
        calibration_id=row.calibration_id, created_utc=row.created_utc,
    )


def upsert_reference_session(session: Session, info: ReferenceSessionInfo) -> ReferenceSessionInfo:
    # The device row must exist (and be flushed) before the session's foreign key is written.
    if info.device_id is not None:
        upsert_device(session, info.device_id, data_kind=info.data_kind)
    row = session.get(ReferenceSessionRow, info.session_id)
    if row is None:
        row = ReferenceSessionRow(session_id=info.session_id)
        session.add(row)
    for field in ("device_id", "source_kind", "data_kind", "start_utc", "end_utc", "n_blocks",
                  "n_samples", "n_gaps", "fs_nominal_hz", "clock_sync_source",
                  "clock_uncertainty_ms", "status", "path", "calibration_id", "created_utc"):
        setattr(row, field, getattr(info, field))
    session.flush()
    return _reference_from_row(row)


def get_reference_session(session: Session, session_id: str) -> Optional[ReferenceSessionInfo]:
    row = session.get(ReferenceSessionRow, session_id)
    return None if row is None else _reference_from_row(row)


def list_reference_sessions(session: Session, limit: int = 100, offset: int = 0) -> list[ReferenceSessionInfo]:
    rows = session.execute(
        select(ReferenceSessionRow).order_by(ReferenceSessionRow.created_utc.desc(),
                                            ReferenceSessionRow.session_id)
        .limit(max(0, limit)).offset(max(0, offset))
    ).scalars().all()
    return [_reference_from_row(r) for r in rows]


def add_reference_blocks(session: Session, session_id: str, rows: list[dict]) -> int:
    """Bulk insert block metadata; duplicates on ``(session_id, seq)`` are ignored."""
    if session.get(ReferenceSessionRow, session_id) is None:
        raise KeyError(session_id)
    inserted = 0
    for raw in rows:
        block = ReferenceBlockRow(
            session_id=session_id,
            seq=int(raw["seq"]),
            sample_index=int(raw["sample_index"]),
            n_samples=int(raw["n_samples"]),
            flags=int(raw.get("flags") or 0),
            ticks_us_start=raw.get("ticks_us_start"),
            ticks_us_end=raw.get("ticks_us_end"),
            host_utc_ns=raw.get("host_utc_ns"),
        )
        try:
            with session.begin_nested():
                session.add(block)
                session.flush()
            inserted += 1
        except IntegrityError:
            logger.debug("duplicate block seq %s for session %s ignored", raw.get("seq"), session_id)
    return inserted


# --------------------------------------------------------------------------- artifacts
def _artifact_from_row(row: ArtifactRow) -> ArtifactRef:
    return ArtifactRef(
        analysis_id=row.analysis_id, name=row.name, relative_path=row.relative_path,
        sha256=row.sha256, size_bytes=row.size_bytes, artifact_type=row.artifact_type,
        created_utc=row.created_utc,
    )


def upsert_artifact(session: Session, ref: ArtifactRef) -> ArtifactRef:
    """One row per (analysis_id, name) holding the latest hash/size."""
    row = session.execute(
        select(ArtifactRow).where(ArtifactRow.analysis_id == ref.analysis_id)
        .where(ArtifactRow.name == ref.name)
    ).scalar_one_or_none()
    if row is None:
        row = ArtifactRow(analysis_id=ref.analysis_id, name=ref.name)
        session.add(row)
    row.relative_path = ref.relative_path
    row.sha256 = ref.sha256
    row.size_bytes = ref.size_bytes
    row.artifact_type = ref.artifact_type
    row.created_utc = ref.created_utc or utcnow()
    session.flush()
    return _artifact_from_row(row)


def list_artifacts(session: Session, analysis_id: str) -> list[ArtifactRef]:
    rows = session.execute(
        select(ArtifactRow).where(ArtifactRow.analysis_id == analysis_id).order_by(ArtifactRow.name)
    ).scalars().all()
    return [_artifact_from_row(r) for r in rows]


# --------------------------------------------------------------------------- audit
def append_audit(session: Session, ev: AuditEvent) -> None:
    """Append one audit event (never update/delete). ``details_hash`` defaults to a canonical hash."""
    details = dict(ev.details or {})
    details_json = canonical_json(details)
    record = AuditEventRow(
        event_utc=ev.event_utc,
        actor=ev.actor,
        action=ev.action,
        object_type=ev.object_type,
        object_id=ev.object_id,
        details_hash=ev.details_hash or sha256_text(details_json),
        details_json=details_json,
    )
    session.add(record)
    session.flush()


def list_audit(session: Session, *, object_id: Optional[str] = None, limit: int = 200) -> list[AuditEvent]:
    query = select(AuditEventRow).order_by(AuditEventRow.event_utc, AuditEventRow.id)
    if object_id is not None:
        query = query.where(AuditEventRow.object_id == object_id)
    rows = session.execute(query.limit(max(0, limit))).scalars().all()
    out: list[AuditEvent] = []
    for r in rows:
        try:
            details = json.loads(r.details_json or "{}")
        except ValueError:  # pragma: no cover
            details = {}
        out.append(AuditEvent(
            event_utc=r.event_utc, actor=r.actor, action=r.action, object_type=r.object_type,
            object_id=r.object_id, details_hash=r.details_hash, details=details,
        ))
    return out
