"""SAMAY core internal data types (CONTRACT v1.0).

These are the *internal* numpy-based types passed between engine modules
(dsp / matching / detection). The JSON/API-facing models live in
app/schemas/science.py. Converters live in app/schemas/convert.py.

Invariants for FrequencyTrace (enforced in __post_init__):
  * t_s, freq_hz, sigma_hz, quality, valid all have identical 1-D length.
  * valid is bool; freq_hz is NaN wherever valid is False.
  * freq_hz is ALWAYS fundamental-equivalent frequency in Hz (harmonic value / k).
    The harmonic's own (un-normalised) value, if kept, is in raw_freq_hz.
  * t_s are seconds relative to t0_utc (t0_utc may be None if unknown).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Optional

import numpy as np

TraceKind = Literal["reference", "audio_harmonic", "audio_fused"]
DataKind = Literal["live", "measured", "synthetic", "placeholder"]


@dataclass
class AudioData:
    """Validated audio ready for analysis. The original file is never modified."""

    samples: np.ndarray  # float64, mono, shape (n,), nominal range [-1, 1]
    sample_rate_hz: float
    n_channels_original: int
    channel_used: str  # "0", "1", ... or "mean"
    duration_s: float
    source_path: str
    source_sha256: Optional[str] = None
    evidence_id: Optional[str] = None
    start_utc: Optional[datetime] = None  # recorded start (tz-aware UTC) if known
    start_utc_uncertainty_ms: Optional[float] = None
    bit_depth: Optional[int] = None
    codec: str = "PCM_WAV"
    data_kind: DataKind = "measured"
    transformations: list[str] = field(default_factory=list)  # every op applied, in order


@dataclass
class FrequencyTrace:
    kind: TraceKind
    t_s: np.ndarray
    freq_hz: np.ndarray
    sigma_hz: np.ndarray  # NaN if unavailable
    quality: np.ndarray  # 0..1
    valid: np.ndarray  # bool
    step_s: float  # nominal spacing of t_s
    t0_utc: Optional[datetime] = None
    harmonic: int = 1  # k for kind == "audio_harmonic"; 1 for fused/reference
    raw_freq_hz: Optional[np.ndarray] = None  # un-normalised harmonic frequency
    snr_db: Optional[np.ndarray] = None
    data_kind: DataKind = "measured"
    meta: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.t_s = np.asarray(self.t_s, dtype=np.float64)
        self.freq_hz = np.asarray(self.freq_hz, dtype=np.float64)
        self.sigma_hz = np.asarray(self.sigma_hz, dtype=np.float64)
        self.quality = np.asarray(self.quality, dtype=np.float64)
        self.valid = np.asarray(self.valid, dtype=bool)
        n = self.t_s.shape[0]
        for name in ("freq_hz", "sigma_hz", "quality", "valid"):
            arr = getattr(self, name)
            if arr.ndim != 1 or arr.shape[0] != n:
                raise ValueError(f"FrequencyTrace.{name} must be 1-D with length {n}, got {arr.shape}")
        if self.t_s.ndim != 1:
            raise ValueError("FrequencyTrace.t_s must be 1-D")
        for opt in ("raw_freq_hz", "snr_db"):
            arr = getattr(self, opt)
            if arr is not None:
                arr = np.asarray(arr, dtype=np.float64)
                if arr.shape != (n,):
                    raise ValueError(f"FrequencyTrace.{opt} must have shape ({n},)")
                setattr(self, opt, arr)
        if self.step_s <= 0:
            raise ValueError("step_s must be > 0")
        # enforce NaN-where-invalid invariant
        self.freq_hz = np.where(self.valid, self.freq_hz, np.nan)
        if np.any(self.valid & ~np.isfinite(self.freq_hz)):
            raise ValueError("valid=True requires finite freq_hz")

    def __len__(self) -> int:
        return int(self.t_s.shape[0])

    @property
    def valid_fraction(self) -> float:
        return float(self.valid.mean()) if len(self) else 0.0

    @property
    def duration_s(self) -> float:
        return float(self.t_s[-1] - self.t_s[0] + self.step_s) if len(self) else 0.0

    def deviation_hz(self, nominal_hz: float = 50.0) -> np.ndarray:
        """Frequency deviation from nominal (NaN where invalid)."""
        return self.freq_hz - nominal_hz

    def utc_at(self, t_s: float) -> Optional[datetime]:
        if self.t0_utc is None:
            return None
        return self.t0_utc + timedelta(seconds=float(t_s))

    def slice_time(self, t_start_s: float, t_end_s: float) -> "FrequencyTrace":
        m = (self.t_s >= t_start_s) & (self.t_s < t_end_s)
        return FrequencyTrace(
            kind=self.kind,
            t_s=self.t_s[m],
            freq_hz=self.freq_hz[m],
            sigma_hz=self.sigma_hz[m],
            quality=self.quality[m],
            valid=self.valid[m],
            step_s=self.step_s,
            t0_utc=self.t0_utc,
            harmonic=self.harmonic,
            raw_freq_hz=None if self.raw_freq_hz is None else self.raw_freq_hz[m],
            snr_db=None if self.snr_db is None else self.snr_db[m],
            data_kind=self.data_kind,
            meta=dict(self.meta),
        )


@dataclass
class RawBlock:
    """One acquisition block as logged by the acquisition receiver (Engineer 01)."""

    seq: int  # monotonically increasing block sequence number
    sample_index: int  # index of FIRST sample of this block since session start
    n_samples: int
    ticks_us_start: Optional[int]  # device monotonic microseconds at first sample (may be None)
    ticks_us_end: Optional[int]  # device monotonic microseconds at last sample
    host_utc_ns: Optional[int]  # laptop UTC (ns since epoch) when block RECEIVED (NOT sample time)
    host_monotonic_ns: Optional[int]
    flags: int  # bit0 overrun/dropped-samples, bit1 clip-suspected, bit2 device-reset-after
    offset_samples: int  # offset of first sample inside samples.bin (in samples, not bytes)


@dataclass
class RawReferenceSession:
    session_id: str
    device_id: str
    samples: np.ndarray  # uint16, raw ADC counts, concatenated
    blocks: list[RawBlock]
    manifest: dict[str, Any]
    data_kind: DataKind = "measured"
    load_warnings: list[str] = field(default_factory=list)


@dataclass
class TimeMapping:
    """Maps sample index -> UTC seconds for a reference session."""

    fs_nominal_hz: float
    fs_est_hz: float
    anchor_sample_index: int
    anchor_utc: datetime  # tz-aware UTC
    uncertainty_ms: float
    residual_rms_ms: float
    method: str  # e.g. "theil_sen_host_utc", "ticks_us_regression", "nominal_only"

    def sample_to_utc(self, sample_index: float) -> datetime:
        dt = (float(sample_index) - self.anchor_sample_index) / self.fs_est_hz
        return self.anchor_utc + timedelta(seconds=dt)


def utc(year: int, month: int, day: int, hour: int = 0, minute: int = 0, second: float = 0.0) -> datetime:
    """Convenience: tz-aware UTC datetime."""
    whole = int(second)
    micro = int(round((second - whole) * 1e6))
    return datetime(year, month, day, hour, minute, whole, micro, tzinfo=timezone.utc)
