"""SAMAY API-facing result schemas (CONTRACT v1.0, Pydantic v2).

NaN is never serialised: invalid numeric values are None (JSON null).
FinalResult is a superset of the shared schema agreed with Engineer 01:
  fields marked ADDITIVE are new -> notify Engineer 01 (they are optional-safe).
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

DataKind = Literal["live", "measured", "synthetic", "placeholder"]

Status = Literal[
    "CONSISTENT_WITH_CLAIMED_INTERVAL",
    "INCONSISTENT_WITH_CLAIMED_INTERVAL",
    "EDIT_INDICATORS",
    "INCONCLUSIVE",
    "TECHNICAL_FAILURE",
]

QualityClass = Literal["usable", "weak", "unusable"]

ReasonCode = Literal[
    "DECODE_FAILURE",
    "INVALID_INPUT",
    "NO_USABLE_ENF",
    "LOW_SNR",
    "SHORT_DURATION",
    "HARMONIC_DISAGREEMENT",
    "REFERENCE_MISSING",
    "REFERENCE_COVERAGE_INSUFFICIENT",
    "REFERENCE_QUALITY_FAILED",
    "REFERENCE_CLOCK_UNCERTAIN",
    "SEARCH_NOT_RUN",
    "NULL_UNAVAILABLE",
    "NOT_SIGNIFICANT",
    "AMBIGUOUS_CANDIDATES",
    "MATCH_SIGNIFICANT",
    "CLAIM_NOT_PROVIDED",
    "CLAIM_CONSISTENT",
    "CLAIM_CONFLICT",
    "EDIT_EVENTS_FLAGGED",
    "EDIT_DETECTOR_UNVALIDATED",
    "TIME_SCALE_ANOMALY",
    "UNCERTAINTY_UNCALIBRATED",
    "SYNTHETIC_DATA",
    "INTERNAL_ERROR",
]


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --------------------------------------------------------------------------- traces
class TraceModel(_M):
    kind: Literal["reference", "audio_harmonic", "audio_fused"]
    harmonic: int = 1
    step_s: float
    t0_utc: Optional[datetime] = None
    t_s: list[float]
    freq_hz: list[Optional[float]]  # fundamental-equivalent, Hz
    sigma_hz: list[Optional[float]]
    quality: list[Optional[float]]
    valid: list[bool]
    raw_freq_hz: Optional[list[Optional[float]]] = None
    snr_db: Optional[list[Optional[float]]] = None
    data_kind: DataKind = "measured"
    meta: dict[str, Any] = Field(default_factory=dict)


class AudioInfo(_M):
    evidence_id: Optional[str] = None
    source_sha256: Optional[str] = None
    sample_rate_hz: float
    n_channels_original: int
    channel_used: str
    duration_s: float
    bit_depth: Optional[int] = None
    codec: str = "PCM_WAV"
    start_utc: Optional[datetime] = None
    start_utc_uncertainty_ms: Optional[float] = None
    data_kind: DataKind = "measured"
    transformations: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- quality
class HarmonicQuality(_M):
    harmonic: int
    nominal_centre_hz: float
    snr_db_median: Optional[float] = None
    snr_db_p10: Optional[float] = None
    peak_sharpness_median: Optional[float] = None
    valid_fraction: float = 0.0
    tracking_continuity: float = 0.0
    freq0_std_hz: Optional[float] = None
    usable: bool = False


class QualityResult(_M):
    evidence_id: Optional[str] = None
    quality_class: QualityClass
    enf_detected: bool
    usable_harmonics: list[int] = Field(default_factory=list)  # harmonic numbers k
    harmonic_quality: list[HarmonicQuality] = Field(default_factory=list)
    clipping_ratio: float = 0.0
    noise_floor_db: Optional[float] = None
    spectral_entropy_median: Optional[float] = None
    valid_window_fraction: float = 0.0
    harmonic_consistency_hz: Optional[float] = None  # median |f0_i - f0_j| across usable harmonics
    reason_codes: list[ReasonCode] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)  # human-readable
    ml_quality: Optional[dict[str, Any]] = None  # Phase 6; deterministic features stay authoritative
    algorithm_version: str
    config_hash: str


class ExtractionResult(_M):
    analysis_id: Optional[str] = None
    evidence_id: Optional[str] = None
    audio: AudioInfo
    harmonic_traces: dict[str, TraceModel] = Field(default_factory=dict)  # key = str(k)
    fused: Optional[TraceModel] = None
    fusion_weights: dict[str, float] = Field(default_factory=dict)  # key = str(k), mean weight
    fusion_method: Optional[str] = None
    disagreement_mask: Optional[list[bool]] = None  # True where harmonics disagree (aligned to fused.t_s)
    quality: QualityResult
    work_fs_hz: dict[str, float] = Field(default_factory=dict)  # per-harmonic actual work rate
    config: dict[str, Any] = Field(default_factory=dict)
    algorithm_version: str
    config_hash: str
    runtime_s: Optional[float] = None


# --------------------------------------------------------------------------- reference
class ReferenceGap(_M):
    start_utc: Optional[datetime] = None
    end_utc: Optional[datetime] = None
    start_s: float
    end_s: float
    reason: str


class ReferenceHealth(_M):
    n_blocks: int = 0
    n_samples: int = 0
    clip_ratio: float = 0.0
    peak_to_peak_counts: Optional[float] = None
    flatline_fraction: float = 0.0
    noise_rms_counts: Optional[float] = None
    estimator_disagreement_rms_mhz: Optional[float] = None  # |A-B| RMS in mHz
    fs_nominal_hz: Optional[float] = None
    fs_est_hz: Optional[float] = None
    clock_uncertainty_ms: Optional[float] = None
    time_mapping_method: Optional[str] = None
    gaps: list[ReferenceGap] = Field(default_factory=list)
    resets: int = 0
    passed: bool = False
    warnings: list[str] = Field(default_factory=list)


class ReferenceResult(_M):
    session_id: str
    device_id: Optional[str] = None
    source_kind: Literal["measured_raw", "prerecorded_trace", "synthetic"]
    data_kind: DataKind = "measured"
    calibration_id: Optional[str] = None
    trace: TraceModel
    trace_estimator_b: Optional[TraceModel] = None  # independent second estimator
    health: ReferenceHealth
    config: dict[str, Any] = Field(default_factory=dict)
    algorithm_version: str
    config_hash: str
    precision_claim: Literal["not_validated", "validated_against_trusted_reference"] = "not_validated"


# --------------------------------------------------------------------------- matching
class MatchCandidate(_M):
    rank: int
    lag_s: float  # offset of audio-trace start relative to reference-trace start
    start_utc: Optional[datetime] = None
    end_utc: Optional[datetime] = None
    correlation: float
    overlap_count: int
    valid_fraction: float
    p_value: Optional[float] = None  # only computed for rank 1


class CorrelationCurve(_M):
    lags_s: list[float]
    rho: list[Optional[float]]


class MatchResult(_M):
    analysis_id: Optional[str] = None
    reference_session_id: Optional[str] = None
    searched: bool
    search_start_utc: Optional[datetime] = None
    search_end_utc: Optional[datetime] = None
    n_lags_tested: int = 0
    candidates: list[MatchCandidate] = Field(default_factory=list)
    best_correlation: Optional[float] = None
    secondary_correlation: Optional[float] = None  # best distinct secondary peak
    null_method: Optional[Literal["segment", "phase_randomized", "block_shuffle"]] = None
    null_replicates: int = 0
    null_scores: list[float] = Field(default_factory=list)  # null maxima (for histogram)
    empirical_p_value: Optional[float] = None
    p_value_unavailable_reason: Optional[str] = None
    candidate_interval_utc: Optional[tuple[datetime, datetime]] = None
    timestamp_uncertainty_ms: Optional[float] = None
    uncertainty_status: Literal["uncalibrated", "calibrated"] = "uncalibrated"
    uncertainty_components_ms: dict[str, float] = Field(default_factory=dict)
    correlation_curve: Optional[CorrelationCurve] = None
    claimed_interval_utc: Optional[tuple[datetime, datetime]] = None
    claim_correlation: Optional[float] = None  # rho at the claimed lag, if inside searched range
    reference_coverage_fraction: Optional[float] = None
    limitations: list[str] = Field(default_factory=list)
    reason_codes: list[ReasonCode] = Field(default_factory=list)
    config: dict[str, Any] = Field(default_factory=dict)
    algorithm_version: str
    config_hash: str
    runtime_s: Optional[float] = None


# --------------------------------------------------------------------------- edits
class EditEvent(_M):
    event_id: str
    time_start_s: float  # relative to audio start
    time_end_s: float
    utc_start: Optional[datetime] = None  # only if a validated timestamp mapping exists
    utc_end: Optional[datetime] = None
    detectors: list[Literal["frequency_jump", "cusum", "phase", "time_scale"]]
    score: float
    class_hint: Literal["cut_or_splice", "insertion", "speed_change", "unknown"] = "unknown"
    features: dict[str, float] = Field(default_factory=dict)
    review_status: Literal["candidate", "reviewed_confirmed", "reviewed_rejected"] = "candidate"
    note: str = "Suspicious signal discontinuity; not proof of deliberate editing."


class EditSeries(_M):
    t_s: list[float]
    residual_z: list[Optional[float]]
    cusum_pos: list[Optional[float]]
    cusum_neg: list[Optional[float]]
    phase_residual_z: Optional[list[Optional[float]]] = None
    phase_t_s: Optional[list[float]] = None


class EditResult(_M):
    analysis_id: Optional[str] = None
    events: list[EditEvent] = Field(default_factory=list)
    series: Optional[EditSeries] = None
    time_scale_estimate: Optional[float] = None  # a_hat; 1.0 = no speed change
    time_scale_sigma: Optional[float] = None
    detector_validated: bool = False
    false_alarm_rate_per_min: Optional[float] = None  # only if validated
    limitations: list[str] = Field(default_factory=list)
    reason_codes: list[ReasonCode] = Field(default_factory=list)
    config: dict[str, Any] = Field(default_factory=dict)
    algorithm_version: str
    config_hash: str


# --------------------------------------------------------------------------- final
class DataProvenance(_M):
    audio: DataKind = "measured"
    reference: DataKind = "measured"


class FinalResult(_M):
    analysis_id: str
    evidence_id: str
    status: Status
    enf_detected: Optional[bool] = None
    quality_class: Optional[QualityClass] = None
    usable_harmonics_hz: list[float] = Field(default_factory=list)
    candidate_interval_utc: Optional[tuple[datetime, datetime]] = None
    correlation: Optional[float] = None
    empirical_p_value: Optional[float] = None
    timestamp_uncertainty_ms: Optional[float] = None
    edit_events: list[EditEvent] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    algorithm_version: str
    # ---- ADDITIVE fields (notify Engineer 01) ----
    timestamp_assessment: Optional[Status] = None  # CONSISTENT/INCONSISTENT/INCONCLUSIVE regardless of edits
    reason_codes: list[ReasonCode] = Field(default_factory=list)
    claimed_interval_utc: Optional[tuple[datetime, datetime]] = None
    uncertainty_status: Literal["uncalibrated", "calibrated"] = "uncalibrated"
    data_provenance: DataProvenance = Field(default_factory=DataProvenance)
    config_hash: str = ""
    created_utc: Optional[datetime] = None


# --------------------------------------------------------------------------- errors / jobs
class ErrorBody(_M):
    code: str  # e.g. "ANALYSIS_NOT_FOUND", "INVALID_CONFIG", "ENGINE_ERROR"
    message: str
    details: Optional[dict[str, Any]] = None


class ErrorResponse(_M):
    error: ErrorBody


JobState = Literal["pending", "running", "completed", "inconclusive", "failed"]


class JobStatus(_M):
    analysis_id: str
    state: JobState
    stage: Optional[str] = None  # e.g. "quality_check", "extraction", "reference_search"
    progress: float = 0.0  # 0..1
    message: Optional[str] = None
    final_status: Optional[Status] = None
    updated_utc: Optional[datetime] = None


# --------------------------------------------------------------------------- hybrid 4-pillar detection (ADDITIVE)
HybridAssessment = Literal[
    "LOW_SYNTHETIC_RISK",
    "ELEVATED_SYNTHETIC_RISK",
    "HIGH_SYNTHETIC_RISK",
    "INCONCLUSIVE",
]


class StreamEvidenceModel(_M):
    stream_name: str
    applicable: bool
    score: Optional[float] = None
    confidence: float
    weight_hint: float = 1.0
    abstention_reason: Optional[str] = None
    features: dict[str, Optional[float]] = Field(default_factory=dict)
    explanations: list[str] = Field(default_factory=list)


class HybridDetectionResult(_M):
    evidence_id: Optional[str] = None
    assessment: HybridAssessment
    fused_score: Optional[float] = None
    confidence: float
    inter_stream_agreement: float
    active_streams: list[str] = Field(default_factory=list)
    abstained_streams: list[str] = Field(default_factory=list)
    stream_weights: dict[str, float] = Field(default_factory=dict)
    inconclusive_reasons: list[str] = Field(default_factory=list)
    streams: list[StreamEvidenceModel] = Field(default_factory=list)
    advisory_only: bool = True
    disclaimer: str = (
        "Experimental multi-stream advisory assessment. Never replaces deterministic ENF "
        "timestamp verification or constitutes court-certified proof."
    )
