"""SQLAlchemy 2.x ORM tables (CONTRACT v1.1 §6).

All datetimes are UTC. SQLite stores them naive (it has no timezone type), so
``UTCDateTime`` normalises to naive-UTC on write and returns tz-aware UTC on
read — a naive datetime is *rejected*, never guessed at.

``audit_events`` is append-only: mapper events raise ``RuntimeError`` on any
UPDATE or DELETE, so the guarantee holds even if a future caller bypasses the
repository functions.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (
    BigInteger, Boolean, DateTime, Float, ForeignKey, Index, Integer, String, Text,
    UniqueConstraint, event,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator


class Base(DeclarativeBase):
    pass


class UTCDateTime(TypeDecorator):
    """Store naive UTC, always hand back a tz-aware UTC datetime."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):  # noqa: D102 - TypeDecorator API
        if value is None:
            return None
        if not isinstance(value, datetime):
            raise TypeError(f"expected datetime, got {type(value)!r}")
        if value.tzinfo is None:
            raise ValueError("naive datetimes are not accepted; pass a tz-aware UTC datetime")
        return value.astimezone(timezone.utc).replace(tzinfo=None)

    def process_result_value(self, value, dialect):  # noqa: D102 - TypeDecorator API
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


class SchemaMetaRow(Base):
    __tablename__ = "schema_meta"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    version: Mapped[str] = mapped_column(String(16), nullable=False)


class DeviceRow(Base):
    __tablename__ = "devices"

    device_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    firmware_version: Mapped[Optional[str]] = mapped_column(String(64))
    last_seen_utc: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    data_kind: Mapped[str] = mapped_column(String(16), default="measured", nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text)


class ReferenceSessionRow(Base):
    __tablename__ = "reference_sessions"

    session_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    device_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("devices.device_id", ondelete="SET NULL"), index=True
    )
    source_kind: Mapped[str] = mapped_column(String(24), default="measured_raw", nullable=False)
    data_kind: Mapped[str] = mapped_column(String(16), default="measured", nullable=False)
    start_utc: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    end_utc: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    n_blocks: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    n_samples: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    n_gaps: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    fs_nominal_hz: Mapped[Optional[float]] = mapped_column(Float)
    clock_sync_source: Mapped[Optional[str]] = mapped_column(String(32))
    clock_uncertainty_ms: Mapped[Optional[float]] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(16), default="closed", nullable=False)
    path: Mapped[str] = mapped_column(Text, default="", nullable=False)
    calibration_id: Mapped[Optional[str]] = mapped_column(String(64))
    created_utc: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)


class ReferenceBlockRow(Base):
    __tablename__ = "reference_blocks"
    __table_args__ = (
        UniqueConstraint("session_id", "seq", name="uq_reference_block_session_seq"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("reference_sessions.session_id", ondelete="CASCADE"), index=True, nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    sample_index: Mapped[int] = mapped_column(BigInteger, nullable=False)
    n_samples: Mapped[int] = mapped_column(Integer, nullable=False)
    flags: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    ticks_us_start: Mapped[Optional[int]] = mapped_column(BigInteger)
    ticks_us_end: Mapped[Optional[int]] = mapped_column(BigInteger)
    host_utc_ns: Mapped[Optional[int]] = mapped_column(BigInteger)


class EvidenceFileRow(Base):
    __tablename__ = "evidence_files"

    evidence_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)  # deliberately NOT unique
    original_filename: Mapped[Optional[str]] = mapped_column(Text)
    original_path: Mapped[Optional[str]] = mapped_column(Text)
    working_copy_path: Mapped[Optional[str]] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    codec: Mapped[Optional[str]] = mapped_column(String(32))
    sample_rate_hz: Mapped[Optional[float]] = mapped_column(Float)
    n_channels: Mapped[Optional[int]] = mapped_column(Integer)
    duration_s: Mapped[Optional[float]] = mapped_column(Float)
    intake_utc: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    source: Mapped[Optional[str]] = mapped_column(String(64))
    consent_recorded: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    data_kind: Mapped[str] = mapped_column(String(16), default="measured", nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="received", nullable=False)
    manifest_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)


Index("ix_evidence_files_sha256", EvidenceFileRow.sha256, unique=False)


class AnalysisRunRow(Base):
    __tablename__ = "analysis_runs"

    analysis_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    evidence_id: Mapped[Optional[str]] = mapped_column(
        String(64), ForeignKey("evidence_files.evidence_id", ondelete="SET NULL"), index=True
    )
    reference_source: Mapped[Optional[str]] = mapped_column(Text)
    claimed_start_utc: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    claimed_end_utc: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    state: Mapped[str] = mapped_column(String(32), default="RECEIVED", nullable=False)
    final_status: Mapped[Optional[str]] = mapped_column(String(48))
    created_utc: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    updated_utc: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    algorithm_version: Mapped[Optional[str]] = mapped_column(String(16))
    config_hash: Mapped[Optional[str]] = mapped_column(String(64))
    error: Mapped[Optional[str]] = mapped_column(Text)
    executor: Mapped[str] = mapped_column(String(32), default="science_examiner", nullable=False)


class StateTransitionRow(Base):
    __tablename__ = "state_transitions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    analysis_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("analysis_runs.analysis_id", ondelete="CASCADE"), index=True, nullable=False
    )
    from_state: Mapped[Optional[str]] = mapped_column(String(32))
    to_state: Mapped[str] = mapped_column(String(32), nullable=False)
    at_utc: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    tool: Mapped[Optional[str]] = mapped_column(String(64))
    duration_ms: Mapped[Optional[float]] = mapped_column(Float)
    ok: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    message: Mapped[Optional[str]] = mapped_column(Text)


class CandidateMatchRow(Base):
    __tablename__ = "candidate_matches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    analysis_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("analysis_runs.analysis_id", ondelete="CASCADE"), index=True, nullable=False
    )
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    lag_s: Mapped[Optional[float]] = mapped_column(Float)
    start_utc: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    end_utc: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    correlation: Mapped[Optional[float]] = mapped_column(Float)
    overlap_count: Mapped[Optional[int]] = mapped_column(Integer)
    valid_fraction: Mapped[Optional[float]] = mapped_column(Float)
    p_value: Mapped[Optional[float]] = mapped_column(Float)


class EditEventRow(Base):
    __tablename__ = "edit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    analysis_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("analysis_runs.analysis_id", ondelete="CASCADE"), index=True, nullable=False
    )
    event_id: Mapped[str] = mapped_column(String(64), nullable=False)
    time_start_s: Mapped[Optional[float]] = mapped_column(Float)
    time_end_s: Mapped[Optional[float]] = mapped_column(Float)
    score: Mapped[Optional[float]] = mapped_column(Float)
    class_hint: Mapped[Optional[str]] = mapped_column(String(24))
    detectors_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    review_status: Mapped[str] = mapped_column(String(24), default="candidate", nullable=False)


class ArtifactRow(Base):
    __tablename__ = "artifacts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    analysis_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("analysis_runs.analysis_id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(32), nullable=False)
    relative_path: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0, nullable=False)
    artifact_type: Mapped[str] = mapped_column(String(16), default="json", nullable=False)
    created_utc: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)


class AuditEventRow(Base):
    __tablename__ = "audit_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_utc: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, index=True)
    actor: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    object_type: Mapped[str] = mapped_column(String(32), nullable=False)
    object_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    details_hash: Mapped[Optional[str]] = mapped_column(String(64))
    details_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)


@event.listens_for(AuditEventRow, "before_update")
def _audit_no_update(mapper, connection, target):  # noqa: ARG001 - SQLAlchemy signature
    raise RuntimeError("audit_events is append-only: UPDATE is forbidden")


@event.listens_for(AuditEventRow, "before_delete")
def _audit_no_delete(mapper, connection, target):  # noqa: ARG001 - SQLAlchemy signature
    raise RuntimeError("audit_events is append-only: DELETE is forbidden")
