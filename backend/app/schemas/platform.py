"""SAMAY platform schemas (CONTRACT v1.1, Pydantic v2): evidence, analysis runs, audit, reference sessions, reports.

ADDITIVE to app/schemas/science.py (nothing there changes). All datetimes are tz-aware UTC.
Paths stored in manifests are POSIX-style and RELATIVE to the data root (never absolute, never backslashes).
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.science import DataKind, ReasonCode, Status

SCHEMA_VERSION = "1.0"

AnalysisStateName = Literal[
    "RECEIVED", "HASHED", "INSPECTED", "REJECTED_FILE", "QUALITY_CHECK", "INSUFFICIENT_SIGNAL",
    "EXTRACTED", "REFERENCE_SEARCH", "MATCH_EVALUATION", "EDIT_REVIEW",
    "REPORT_READY", "CLOSED", "TECHNICAL_FAILURE",
]
EvidenceStatus = Literal["received", "verified", "rejected", "archived"]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- evidence
class EvidenceManifest(_M):
    schema_version: str = SCHEMA_VERSION
    evidence_id: str
    original_filename: str  # as supplied by the client (display only, never used as a path)
    original_path: str  # relative POSIX path of the immutable original
    working_copy_path: Optional[str] = None  # relative POSIX path of the working copy
    size_bytes: int
    sha256: str  # SHA-256 of the ORIGINAL bytes (lowercase hex, 64 chars)
    hash_algorithm: Literal["SHA-256"] = "SHA-256"
    codec: Optional[str] = None
    sample_rate_hz: Optional[float] = None
    n_channels: Optional[int] = None
    duration_s: Optional[float] = None
    bit_depth: Optional[int] = None
    intake_utc: datetime
    source: str = "upload"  # "upload" | "recorder" | "synthetic_demo" | free text
    transfer_method: str = "http_upload"
    recorder_device: Optional[str] = None
    recording_start_utc: Optional[datetime] = None  # the CLAIMED recording start (written to the audio sidecar)
    clock_uncertainty_ms: Optional[float] = None
    environment: Optional[str] = None
    source_distance_m: Optional[float] = None
    consent_recorded: bool = False
    consent_note: Optional[str] = None
    data_kind: DataKind = "measured"
    known_transformations: list[str] = Field(default_factory=list)
    status: EvidenceStatus = "received"
    notes: Optional[str] = None
    duplicate_of: Optional[str] = None  # evidence_id of an earlier intake with the same sha256 (kept as a new record)


# --------------------------------------------------------------------------- analysis runs / audit
class StateTransition(_M):
    analysis_id: str
    from_state: Optional[AnalysisStateName] = None
    to_state: AnalysisStateName
    at_utc: datetime
    tool: Optional[str] = None
    duration_ms: Optional[float] = None
    ok: bool = True
    message: Optional[str] = None


class AnalysisRun(_M):
    analysis_id: str
    evidence_id: Optional[str] = None
    reference_source: Optional[str] = None
    claimed_interval_utc: Optional[tuple[datetime, datetime]] = None
    state: AnalysisStateName = "RECEIVED"
    final_status: Optional[Status] = None
    created_utc: datetime
    updated_utc: datetime
    algorithm_version: str
    config_hash: Optional[str] = None
    error: Optional[str] = None
    executor: Literal["science_examiner", "agent"] = "science_examiner"
    transitions: list[StateTransition] = Field(default_factory=list)


class AuditEvent(_M):
    event_utc: datetime
    actor: str  # "system" | "api" | "receiver" | "examiner" | "agent" | "operator:<name>"
    action: str  # e.g. "evidence.intake", "analysis.transition", "report.generated"
    object_type: str
    object_id: str
    details_hash: Optional[str] = None
    details: dict[str, Any] = Field(default_factory=dict)


class ArtifactRef(_M):
    analysis_id: str
    name: str  # quality | extraction | reference | match | edits | final | job | request | report_en | report_ne | manifest
    relative_path: str
    sha256: str
    size_bytes: int
    artifact_type: str = "json"
    created_utc: Optional[datetime] = None


class AnalysisStartRequest(_M):
    """Integrated-mode request: the audio comes from an already-ingested evidence record."""

    evidence_id: str
    reference_source: str  # session id, session directory under data/reference, or a .csv path under data root
    claimed_interval_utc: Optional[tuple[datetime, datetime]] = None
    extraction: Optional[dict[str, Any]] = None
    reference: Optional[dict[str, Any]] = None
    match: Optional[dict[str, Any]] = None
    edits: Optional[dict[str, Any]] = None
    verdict: Optional[dict[str, Any]] = None


# --------------------------------------------------------------------------- reference sessions / device
class ReferenceSessionInfo(_M):
    session_id: str
    device_id: Optional[str] = None
    source_kind: Literal["measured_raw", "prerecorded_trace", "synthetic"] = "measured_raw"
    data_kind: DataKind = "measured"
    start_utc: Optional[datetime] = None
    end_utc: Optional[datetime] = None
    n_blocks: int = 0
    n_samples: int = 0
    n_gaps: int = 0
    fs_nominal_hz: Optional[float] = None
    clock_sync_source: Optional[str] = None
    clock_uncertainty_ms: Optional[float] = None
    status: Literal["active", "closed", "aborted"] = "closed"
    path: str  # relative POSIX path of the session directory under the data root
    calibration_id: Optional[str] = None
    created_utc: Optional[datetime] = None


class DeviceStatus(_M):
    device_id: str
    connected: bool
    data_kind: DataKind = "measured"  # "synthetic" for the simulator
    last_seen_utc: Optional[datetime] = None
    firmware_version: Optional[str] = None
    uptime_s: Optional[float] = None
    blocks_received: int = 0
    blocks_dropped: int = 0
    crc_errors: int = 0
    last_sequence: Optional[int] = None
    fs_nominal_hz: Optional[float] = None
    fs_est_hz: Optional[float] = None


class ReferenceStatus(_M):
    device: Optional[DeviceStatus] = None
    active_session: Optional[ReferenceSessionInfo] = None
    healthy: bool = False
    warnings: list[str] = Field(default_factory=list)
    data_kind: DataKind = "measured"


class ReferenceLatest(_M):
    session_id: Optional[str] = None
    timestamp_utc: Optional[datetime] = None
    frequency_hz: Optional[float] = None
    quality: Optional[float] = None
    gap_flag: bool = False
    data_kind: DataKind = "measured"
    note: Optional[str] = None


# --------------------------------------------------------------------------- reports
class ReportDocument(_M):
    report_id: str  # equals analysis_id
    analysis_id: str
    evidence_id: Optional[str] = None
    language: Literal["en", "ne"]
    created_utc: datetime
    status: Status
    timestamp_assessment: Optional[Status] = None
    headline: str
    summary_sentences: list[str]
    key_numbers: dict[str, str] = Field(default_factory=dict)  # label -> formatted value ("p = 0.001 (M=199)")
    quality_lines: list[str] = Field(default_factory=list)
    match_lines: list[str] = Field(default_factory=list)
    edit_lines: list[str] = Field(default_factory=list)
    limitations: list[str]
    reason_codes: list[ReasonCode] = Field(default_factory=list)
    provenance: dict[str, str] = Field(default_factory=dict)  # audio/reference data kinds, reference session id ...
    hashes: dict[str, str] = Field(default_factory=dict)  # evidence sha256, config_hash, artifact hashes
    algorithm_version: str
    template_version: str
    generated_by: Literal["deterministic_template", "llm_explained"] = "deterministic_template"
    text_markdown: str


class ReportManifest(_M):
    analysis_id: str
    created_utc: datetime
    artifacts: list[ArtifactRef]
    manifest_sha256: str  # sha256 over the canonical JSON of `artifacts`


class ModelInfo(_M):
    name: str
    kind: Literal["quality", "edit"]
    sha256: str
    hash_ok: bool
    trained_on_data_kinds: list[str]
    model_version: str
    advisory: bool = True
    card_path: Optional[str] = None
    notes: list[str] = Field(default_factory=list)
