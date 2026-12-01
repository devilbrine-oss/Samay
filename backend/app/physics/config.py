"""SAMAY configuration objects (CONTRACT v1.0).

All algorithm parameters live here. Every default marked PROVISIONAL is an
engineering starting value taken from the blueprint's guidance. It is NOT
validated on real data. Never present a provisional default as validated.
Every analysis stores the full config + config_hash (see config_hash()).
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

ALGORITHM_VERSION = "0.1.0"
NOMINAL_HZ = 50.0


class _Cfg(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


def config_hash(*cfgs: BaseModel) -> str:
    """Stable sha256 over canonical JSON of one or more config models."""
    payload = [c.model_dump(mode="json") for c in cfgs]
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


# --------------------------------------------------------------------------- reference
class ReferenceConfig(_Cfg):
    nominal_hz: float = NOMINAL_HZ
    # conditioning band-pass (zero-phase) applied to the raw reference waveform
    condition_half_width_hz: float = 8.0  # PROVISIONAL
    condition_order: int = 4
    # per-cycle estimates are aggregated onto a uniform output grid
    output_step_s: float = 1.0
    zc_median_cycles: int = 5  # PROVISIONAL: short median over cycles before aggregation
    min_cycles_per_bin: int = 20  # bin invalid if fewer valid cycles (PROVISIONAL)
    # health thresholds (ADC counts are 12-bit: 0..4095)
    clip_low_counts: int = 5
    clip_high_counts: int = 4090
    max_clip_ratio: float = 0.01
    min_peak_to_peak_counts: float = 200.0
    flatline_std_counts: float = 3.0
    estimator_disagreement_max_mhz: float = 10.0  # PROVISIONAL (|A-B| RMS)
    # time mapping
    time_mapping_method: Literal["auto", "ticks_us", "host_utc", "nominal"] = "auto"
    # NEVER bridge gaps with synthetic values; kept at 0 on purpose
    max_bridge_s: float = 0.0


# --------------------------------------------------------------------------- extraction
class QualityConfig(_Cfg):
    # all PROVISIONAL, to be tuned on real recordings
    snr_usable_db: float = 8.0
    snr_weak_db: float = 3.0
    valid_fraction_usable: float = 0.70
    valid_fraction_weak: float = 0.30
    min_usable_duration_s: float = 25.0  # DEMO: lowered from 60.0 for <= 30s live demos
    max_clipping_ratio: float = 0.01
    harmonic_disagreement_max_hz: float = 0.02  # |f0_k - f0_ref_harmonic| tolerance (fundamental-equiv)
    noise_band_inner_hz: float = 2.0  # noise band = [c-outer,c-inner] U [c+inner,c+outer]
    noise_band_outer_hz: float = 6.0


class ExtractionConfig(_Cfg):
    nominal_hz: float = NOMINAL_HZ
    harmonics: list[int] = Field(default_factory=lambda: [2, 3, 4])  # 100/150/200 Hz
    primary_harmonic: int = 2
    band_half_width_hz: float = 1.0  # narrow band around k*nominal (blueprint: ~0.5-1 Hz)
    work_fs_factor: float = 2.4  # work rate ~ 2.4 * centre (blueprint rule of thumb)
    bandpass_order: int = 6
    window_s: float = 8.0  # DEMO: lowered from 16.0 for <= 30s live demos (bin spacing = 1/window_s before zero-padding)
    hop_s: float = 0.5  # DEMO: lowered from 1.0 for finer time resolution in 30s demos
    window_function: Literal["hann", "hamming"] = "hann"
    zero_pad_factor: int = 8
    peak_interpolation: Literal["parabolic_log", "none"] = "parabolic_log"
    tracking_method: Literal["peak", "viterbi"] = "viterbi"
    n_candidate_peaks: int = 3
    # tracker: cost = -log(mag_rel) + jump_lambda * (d f0 / jump_sigma_hz_per_s / step)^2  (fundamental-equiv)
    jump_sigma_hz_per_s: float = 0.01  # PROVISIONAL
    jump_lambda: float = 1.0
    fusion_method: Literal["inverse_variance", "quality_weighted", "unweighted"] = "inverse_variance"
    quality: QualityConfig = Field(default_factory=QualityConfig)


# --------------------------------------------------------------------------- matching
class MatchConfig(_Cfg):
    nominal_hz: float = NOMINAL_HZ
    step_s: float = 1.0  # both traces must be on this grid
    min_overlap_s: float = 25.0  # DEMO: lowered from 60.0 for <= 30s live demos
    min_valid_fraction: float = 0.60  # valid overlapped samples / total overlap
    detrend: Literal["none", "mean", "linear", "moving_mean"] = "mean"
    detrend_window_s: float = 120.0  # used by moving_mean
    standardize: bool = True
    search_start_utc: Optional[datetime] = None  # None => whole reference coverage
    search_end_utc: Optional[datetime] = None
    n_null: int = 999
    # auto: "segment" if the reference has room outside the searched region, else "phase_randomized"
    null_method: Literal["auto", "segment", "phase_randomized", "block_shuffle"] = "auto"
    null_guard_s: float = 600.0  # segment-null: exclusion margin around search range
    block_len_s: float = 30.0  # block_shuffle block length
    alpha: float = 0.01
    min_correlation: float = 0.3  # PROVISIONAL gate for "match candidate"
    ambiguity_margin: float = 0.05  # best rho must beat best distinct secondary peak by this
    peak_exclusion_s: float = 30.0  # lags within this of a peak are the same peak
    n_candidates: int = 5
    random_seed: int = 12345
    # timestamp uncertainty is "uncalibrated" unless a validation study sets this True
    uncertainty_calibrated: bool = False


# --------------------------------------------------------------------------- edit analysis
class EditConfig(_Cfg):
    nominal_hz: float = NOMINAL_HZ
    baseline: Literal["robust", "gaussian"] = "robust"  # robust: median/MAD
    cusum_k: float = 0.5  # reference allowance (sigma units) PROVISIONAL
    # decision threshold (sigma units) PROVISIONAL. h=8.0 (was 6.0): simulated
    # ARL0 = 9,093 samples at k=0.5 (4000 runs, 30k cap) vs 1,252 at h=6, i.e.
    # ~2.5 h of 1 s data per false alarm instead of ~21 min, while a sustained
    # +1.5 sigma shift still alarms in 8.2 samples on average (p95 = 14).
    cusum_h: float = 8.0
    jump_z_threshold: float = 5.0  # |standardised first difference| single-point flag
    phase_z_threshold: float = 6.0
    merge_gap_s: float = 5.0
    min_event_score: float = 1.0
    min_valid_fraction: float = 0.5
    time_scale_threshold: float = 0.005  # |a_hat - 1| above this is flagged (PROVISIONAL)
    detector_validated: bool = False  # set True only after false-alarm study


# --------------------------------------------------------------------------- verdict
class VerdictConfig(_Cfg):
    alpha: float = 0.01
    min_null_replicates: int = 199  # below this p-value is "unavailable"
    require_reference_coverage_fraction: float = 0.95  # of the audio duration inside reference coverage
    edit_min_score: float = 1.0  # events below are not reported as EDIT_INDICATORS
    # claim is CONSISTENT if |claim_offset_from_best| <= claim_tolerance_s + uncertainty_multiplier * timestamp_uncertainty
    claim_tolerance_s: float = 30.0
    uncertainty_multiplier: float = 2.0
    max_reference_clock_uncertainty_ms: float = 5000.0  # above this: REFERENCE_CLOCK_UNCERTAIN limitation (not a block)
    require_reference_health_for_raw: bool = True
