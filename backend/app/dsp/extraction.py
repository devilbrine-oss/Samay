"""ENF extraction orchestrator + FrequencyTrace adapter.

Public API
----------
    ExtractionArtifacts                     (dataclass)
    extract_enf_array(audio, cfg)           -> ExtractionArtifacts
    compute_spectrogram_view(audio, cfg, *, harmonic, max_frames) -> dict
    resample_trace_to_step(trace, step_s)   -> FrequencyTrace
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

from app.dsp.frequency import stft_frames  # noqa: F401  (re-exported for tests)
from app.dsp.harmonics import HarmonicProduct, extract_harmonic
from app.dsp.fusion import FusionResult, fuse_harmonics
from app.dsp.quality import compute_quality
from app.dsp.types import AudioData, FrequencyTrace
from app.physics.config import ALGORITHM_VERSION, ExtractionConfig

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------- dataclass
@dataclass
class ExtractionArtifacts:
    """All outputs of the extraction stage.

    Attributes
    ----------
    harmonic_traces : dict[int, FrequencyTrace]
        Per-harmonic fundamental-equivalent traces (kind="audio_harmonic").
    fused : FrequencyTrace or None
        Fused trace (kind="audio_fused"); None if fusion was not possible.
    fusion_weights : dict[int, float]
        Mean weight per harmonic used in fusion.
    disagreement_mask : np.ndarray or None
        Bool mask aligned to ``fused.t_s`` (True where harmonics disagreed).
    quality : dict
        Pre-shaped ``QualityResult`` fields (see ``app.dsp.quality``).
    work_fs_hz : dict[int, float]
        Actual work rate used per harmonic (Hz).
    products : dict[int, HarmonicProduct]
        Full per-harmonic products (kept for B5 phase analysis + dashboard).
    skipped_harmonics : dict[int, str]
        Harmonics that could not be extracted at this ``fs`` (k → reason).
    """

    harmonic_traces: dict[int, FrequencyTrace]
    fused: Optional[FrequencyTrace]
    fusion_weights: dict[int, float]
    disagreement_mask: Optional[np.ndarray]
    quality: dict
    work_fs_hz: dict[int, float]
    products: dict[int, HarmonicProduct] = field(default_factory=dict)
    skipped_harmonics: dict[int, str] = field(default_factory=dict)


# --------------------------------------------------------------------------- helpers
def _compute_audio_stats(audio: AudioData) -> dict:
    """Cheap audio-level statistics for the quality classifier.

    Clipping ratio: fraction of samples with |x| ≥ 0.999 (assumes float
    samples already in the [-1, 1] range per AudioData contract).
    Noise floor: not estimated here (returned as None).
    """
    x = audio.samples
    if x.size == 0:
        return {"clipping_ratio": 0.0, "noise_floor_db": None}
    clip_thresh = 0.999
    n_clip = int(np.sum(np.abs(x) >= clip_thresh))
    return {
        "clipping_ratio": float(n_clip) / float(x.size),
        "noise_floor_db": None,
    }


def _make_harmonic_trace(
    prod: HarmonicProduct,
    audio: AudioData,
    cfg: ExtractionConfig,
) -> FrequencyTrace:
    q_arr = np.clip(
        (prod.snr_db - cfg.quality.snr_weak_db)
        / max(cfg.quality.snr_usable_db - cfg.quality.snr_weak_db, 1e-9),
        0.0,
        1.0,
    )
    q_arr = np.where(np.isfinite(q_arr), q_arr, 0.0)
    return FrequencyTrace(
        kind="audio_harmonic",
        t_s=prod.times_s.copy(),
        freq_hz=prod.freq0_hz.copy(),
        sigma_hz=prod.sigma0_hz.copy(),
        quality=q_arr,
        valid=prod.valid.copy(),
        step_s=float(cfg.hop_s),
        t0_utc=audio.start_utc,
        harmonic=int(prod.k),
        raw_freq_hz=prod.raw_freq_hz.copy(),
        snr_db=prod.snr_db.copy(),
        data_kind=audio.data_kind,
        meta={
            "work_fs_hz": float(prod.work_fs_hz),
            "window_s": float(cfg.window_s),
            "hop_s": float(cfg.hop_s),
            "algorithm_version": ALGORITHM_VERSION,
        },
    )


def _make_fused_trace(
    fusion: FusionResult,
    audio: AudioData,
    cfg: ExtractionConfig,
) -> FrequencyTrace:
    denom = max(len(cfg.harmonics), 1)
    q_arr = np.clip(fusion.n_used / float(denom), 0.0, 1.0)
    return FrequencyTrace(
        kind="audio_fused",
        t_s=fusion.times_s.copy(),
        freq_hz=fusion.freq0_hz.copy(),
        sigma_hz=fusion.sigma0_hz.copy(),
        quality=q_arr,
        valid=fusion.valid.copy(),
        step_s=float(cfg.hop_s),
        t0_utc=audio.start_utc,
        harmonic=1,
        raw_freq_hz=None,
        snr_db=None,
        data_kind=audio.data_kind,
        meta={
            "method": fusion.method,
            "n_harmonics_configured": int(denom),
            "algorithm_version": ALGORITHM_VERSION,
        },
    )


# --------------------------------------------------------------------------- main orchestrator
def extract_enf_array(
    audio: AudioData, cfg: ExtractionConfig
) -> ExtractionArtifacts:
    """Extract every configured harmonic, fuse, and classify quality.

    Parameters
    ----------
    audio : AudioData
        Already-loaded audio.  ``audio.samples`` must be float in [-1, 1].
    cfg : ExtractionConfig

    Returns
    -------
    ExtractionArtifacts

    Notes
    -----
    Harmonics whose ``fs`` is too low are *skipped* (recorded in
    ``skipped_harmonics`` with the ValueError text), not raised.
    Deterministic: same inputs + same cfg ⇒ identical outputs.
    """
    t_start = time.perf_counter()

    products: dict[int, HarmonicProduct] = {}
    harmonic_traces: dict[int, FrequencyTrace] = {}
    work_fs_hz: dict[int, float] = {}
    skipped: dict[int, str] = {}

    for k in cfg.harmonics:
        try:
            prod = extract_harmonic(
                audio.samples, audio.sample_rate_hz, int(k), cfg,
                keep_narrowband=True,
            )
        except ValueError as exc:
            logger.info("Skipping harmonic k=%d: %s", k, exc)
            skipped[int(k)] = str(exc)
            continue
        products[int(k)] = prod
        work_fs_hz[int(k)] = float(prod.work_fs_hz)
        harmonic_traces[int(k)] = _make_harmonic_trace(prod, audio, cfg)

    # ---- fusion
    fusion: Optional[FusionResult] = None
    if len(products) >= 1:
        try:
            fusion = fuse_harmonics(products, cfg)
        except ValueError as exc:
            logger.warning("Fusion failed: %s", exc)
            fusion = None

    fused_trace: Optional[FrequencyTrace] = None
    disagreement_mask: Optional[np.ndarray] = None
    fusion_weights: dict[int, float] = {}
    if fusion is not None:
        fused_trace = _make_fused_trace(fusion, audio, cfg)
        disagreement_mask = fusion.disagreement_mask.copy()
        fusion_weights = {int(k): float(v) for k, v in fusion.mean_weight.items()}

    # ---- quality
    audio_stats = _compute_audio_stats(audio)
    quality_dict = compute_quality(
        products, fusion, audio_stats, float(audio.duration_s), cfg
    )

    runtime_s = time.perf_counter() - t_start
    logger.info(
        "extract_enf_array: %d/%d harmonics ok, %d skipped, quality=%s, "
        "runtime=%.2f s",
        len(products), len(cfg.harmonics), len(skipped),
        quality_dict.get("quality_class"), runtime_s,
    )

    return ExtractionArtifacts(
        harmonic_traces=harmonic_traces,
        fused=fused_trace,
        fusion_weights=fusion_weights,
        disagreement_mask=disagreement_mask,
        quality=quality_dict,
        work_fs_hz=work_fs_hz,
        products=products,
        skipped_harmonics=skipped,
    )


# --------------------------------------------------------------------------- spectrogram for the dashboard
def compute_spectrogram_view(
    audio: AudioData,
    cfg: ExtractionConfig,
    *,
    harmonic: int = 2,
    max_frames: int = 600,
) -> dict:
    """Produce a narrow-band spectrogram view for the dashboard.

    Parameters
    ----------
    audio : AudioData
    cfg : ExtractionConfig
    harmonic : int, default 2
        Harmonic to visualise (typically 2 = 100 Hz).
    max_frames : int, default 600
        Maximum frames in the returned view; longer clips are decimated
        uniformly by frame index (NOT in time).

    Returns
    -------
    dict
        ``{"freqs_hz": list[float], "times_s": list[float],
           "mag_db": list[list[float|None]], "data_kind": DataKind,
           "harmonic": int}``.  Invalid cells are ``NaN`` in the numpy
        array and will be converted to ``None`` by the caller (services).

    Notes
    -----
    Returns empty lists on extraction failure (e.g. fs too low).
    """
    empty = {
        "freqs_hz": [],
        "times_s": [],
        "mag_db": [],
        "data_kind": audio.data_kind,
        "harmonic": int(harmonic),
    }
    try:
        prod = extract_harmonic(
            audio.samples, audio.sample_rate_hz, int(harmonic), cfg,
            keep_narrowband=True,
        )
    except ValueError:
        return empty
    if prod.narrowband is None or prod.narrowband_fs_hz is None:
        return empty

    centre = float(harmonic) * float(cfg.nominal_hz)
    hw = float(cfg.band_half_width_hz)
    spec = stft_frames(
        prod.narrowband, prod.narrowband_fs_hz,
        window_s=float(cfg.window_s),
        hop_s=float(cfg.hop_s),
        zero_pad_factor=int(cfg.zero_pad_factor),
        f_lo=centre - hw,
        f_hi=centre + hw,
    )
    if spec.mag.shape[0] == 0:
        return empty

    safe = np.where(np.isfinite(spec.mag), spec.mag + 1e-12, np.nan)
    with np.errstate(divide="ignore", invalid="ignore"):
        mag_db = 20.0 * np.log10(safe)
    mag_db = np.clip(mag_db, -240.0, None)

    n = mag_db.shape[0]
    if n > int(max_frames):
        idx = np.linspace(0, n - 1, int(max_frames)).astype(np.int64)
        mag_db = mag_db[idx]
        times = spec.times_s[idx]
    else:
        times = spec.times_s

    return {
        "freqs_hz": spec.freqs_hz.tolist(),
        "times_s": times.tolist(),
        "mag_db": mag_db.tolist(),
        "data_kind": audio.data_kind,
        "harmonic": int(harmonic),
    }


# --------------------------------------------------------------------------- resampling
def resample_trace_to_step(
    trace: FrequencyTrace, step_s: float
) -> FrequencyTrace:
    """Bin-average a FrequencyTrace onto a new uniform time grid.

    * Bins are ``[t_out - step/2, t_out + step/2)``; only ``valid`` source
      frames contribute.
    * Empty or fully-invalid bins are NaN / ``valid=False`` (no
      interpolation across gaps — per CONTEXT §2 rule 1).
    * The output grid starts at ``trace.t_s[0]``; ends at the last output
      time such that ``t_out <= trace.t_s[-1]``.

    Parameters
    ----------
    trace : FrequencyTrace
    step_s : float
        Target step in seconds (> 0).

    Returns
    -------
    FrequencyTrace
        New trace with the requested step.  If ``trace.step_s == step_s``
        a copy of the input is returned.

    Raises
    ------
    ValueError
        If ``step_s <= 0``.
    """
    if step_s <= 0:
        raise ValueError(f"step_s must be > 0, got {step_s}")

    if trace.t_s.size == 0:
        return FrequencyTrace(
            kind=trace.kind,
            t_s=np.empty(0, dtype=np.float64),
            freq_hz=np.empty(0, dtype=np.float64),
            sigma_hz=np.empty(0, dtype=np.float64),
            quality=np.empty(0, dtype=np.float64),
            valid=np.empty(0, dtype=bool),
            step_s=float(step_s),
            t0_utc=trace.t0_utc,
            harmonic=trace.harmonic,
            raw_freq_hz=None if trace.raw_freq_hz is None else np.empty(0),
            snr_db=None if trace.snr_db is None else np.empty(0),
            data_kind=trace.data_kind,
            meta={**dict(trace.meta), "original_step_s": float(trace.step_s)},
        )

    if float(trace.step_s) == float(step_s):
        # Return a copy so callers can't mutate the original.
        return FrequencyTrace(
            kind=trace.kind,
            t_s=trace.t_s.copy(),
            freq_hz=trace.freq_hz.copy(),
            sigma_hz=trace.sigma_hz.copy(),
            quality=trace.quality.copy(),
            valid=trace.valid.copy(),
            step_s=float(trace.step_s),
            t0_utc=trace.t0_utc,
            harmonic=trace.harmonic,
            raw_freq_hz=None if trace.raw_freq_hz is None else trace.raw_freq_hz.copy(),
            snr_db=None if trace.snr_db is None else trace.snr_db.copy(),
            data_kind=trace.data_kind,
            meta=dict(trace.meta),
        )

    t0 = float(trace.t_s[0])
    t_end = float(trace.t_s[-1])
    n_out = int(np.floor((t_end - t0) / step_s + 1e-9)) + 1
    t_out = t0 + np.arange(n_out, dtype=np.float64) * float(step_s)

    def _bin_mean(values: np.ndarray) -> np.ndarray:
        out = np.full(n_out, np.nan, dtype=np.float64)
        for i, t in enumerate(t_out):
            lo = t - float(step_s) / 2.0
            hi = t + float(step_s) / 2.0
            mask = (trace.t_s >= lo) & (trace.t_s < hi) & trace.valid
            if not mask.any():
                continue
            vals = values[mask]
            finite = vals[np.isfinite(vals)]
            if finite.size > 0:
                out[i] = float(np.mean(finite))
        return out

    freq_out = _bin_mean(trace.freq_hz)
    sigma_out = _bin_mean(trace.sigma_hz)
    quality_out = _bin_mean(trace.quality)
    valid_out = np.isfinite(freq_out)

    raw_out = None if trace.raw_freq_hz is None else _bin_mean(trace.raw_freq_hz)
    snr_out = None if trace.snr_db is None else _bin_mean(trace.snr_db)

    return FrequencyTrace(
        kind=trace.kind,
        t_s=t_out,
        freq_hz=freq_out,
        sigma_hz=sigma_out,
        quality=quality_out,
        valid=valid_out,
        step_s=float(step_s),
        t0_utc=trace.t0_utc,
        harmonic=trace.harmonic,
        raw_freq_hz=raw_out,
        snr_db=snr_out,
        data_kind=trace.data_kind,
        meta={**dict(trace.meta), "original_step_s": float(trace.step_s)},
    )
