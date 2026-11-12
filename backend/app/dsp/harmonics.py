"""Extraction of one ENF harmonic from raw audio.

The pipeline per harmonic:

1. DC removal on the raw audio.
2. Anti-aliased downsampling to ~``factor · k · nominal_hz`` (work rate).
3. Wide copy of the work-rate signal (kept for SNR estimation).
4. Narrow-band Butterworth around ``k · nominal_hz ± band_half_width_hz``.
5. Zero-padded STFT of the narrow-band signal.
6. Per-frame peak candidates, tracked with Viterbi (or greedy baseline).
7. Per-frame SNR from a second STFT on the wide work-rate signal.
8. Rolling-MAD σ₀ heuristic.
9. Validity mask (finite, not at edge, inside filter-settle margins,
   above SNR floor).

Everything is deterministic and pure — no file/network I/O.

SNR formula (per frame)
-----------------------
Let ``f_t`` be the tracked harmonic frequency and ``res = 1/window_s`` the
true resolving power.  Let ``B_sig`` be the wide-STFT bins within
``±1.5·res`` of ``f_t`` and ``B_noise`` the wide-STFT bins inside the noise
bands ``[c−outer, c−inner] ∪ [c+inner, c+outer]`` with ``c = k·nominal_hz``.
Then

    P_signal    = Σ_{b ∈ B_sig}   mag_b²
    noise_psd   = median_{b ∈ B_noise} mag_b²
    SNR_dB      = 10·log10( P_signal / (noise_psd · |B_sig|) )

The ``|B_sig|`` factor puts noise and signal on the same total bandwidth.

σ₀ heuristic (per frame)
------------------------
``σ₀`` = rolling median absolute deviation (window of 9 frames, scaled by
1.4826 to approximate Gaussian σ) of ``freq0_hz``, floored at 1 mHz.  This
is an *empirical* scatter estimate, **not** a calibrated uncertainty; the
``sigma_hz`` field carries that label in the docstring of
``FrequencyTrace``.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from app.dsp.filtering import (
    edge_mask,
    narrowband_filter,
    settle_time_s,
)
from app.dsp.frequency import (
    candidate_peaks,
    estimate_peaks,
)
from app.dsp.preprocessing import remove_dc, to_work_rate
from app.dsp.spectral import SpectrogramResult, stft_frames
from app.dsp.tracking import track_peak, track_viterbi
from app.physics.config import ExtractionConfig

logger = logging.getLogger(__name__)


# --------------------------------------------------------------------------- dataclass
@dataclass
class HarmonicProduct:
    """Per-harmonic extraction output.

    Attributes
    ----------
    k : int
        Harmonic number (2 for 100 Hz, 3 for 150 Hz, …).
    work_fs_hz : float
        Actual work rate in Hz (``fs_in · up / down``, not the target).
    times_s : np.ndarray
        Frame-centre times in seconds from audio start.
    raw_freq_hz : np.ndarray
        Harmonic's own frequency estimate (≈ k·50 Hz); NaN where invalid.
    freq0_hz : np.ndarray
        ``raw_freq_hz / k`` (fundamental-equivalent); NaN where invalid.
    sigma0_hz : np.ndarray
        Rolling-MAD heuristic estimate of per-frame fundamental-frequency
        scatter (floored at 1 mHz).  Not a calibrated uncertainty.
    snr_db : np.ndarray
        Per-frame SNR (dB) per the formula in the module docstring.
    peak_sharpness, peak_width_hz, n_competing : np.ndarray
        Global in-band peak statistics from ``estimate_peaks``.
    valid : np.ndarray (bool)
        Frame is inside filter-settle margins, not at edge, finite track,
        SNR above floor.
    track_cost : np.ndarray
        Cumulative Viterbi path cost (or per-frame emission cost for the
        greedy baseline).
    narrowband : np.ndarray or None
        Narrow-band filtered signal at the work rate (kept for B5 phase
        analysis if ``keep_narrowband=True``).
    narrowband_fs_hz : float or None
        Work rate of ``narrowband``.
    spectral_entropy : np.ndarray
        Per-frame in-band normalised spectral entropy (0..1).
    """

    k: int
    work_fs_hz: float
    times_s: np.ndarray
    raw_freq_hz: np.ndarray
    freq0_hz: np.ndarray
    sigma0_hz: np.ndarray
    snr_db: np.ndarray
    peak_sharpness: np.ndarray
    peak_width_hz: np.ndarray
    n_competing: np.ndarray
    valid: np.ndarray
    track_cost: np.ndarray
    narrowband: Optional[np.ndarray]
    narrowband_fs_hz: Optional[float]
    spectral_entropy: np.ndarray


# --------------------------------------------------------------------------- helpers
def _rolling_mad_strict(
    x: np.ndarray, width: int = 9, min_periods: int = 3
) -> np.ndarray:
    """Rolling median absolute deviation, scaled by 1.4826, floored at 1 mHz.

    Parameters
    ----------
    x : array_like
        1-D input (may contain NaN).
    width : int, default 9
        Window length (odd is recommended).
    min_periods : int, default 3
        Minimum finite values per window; otherwise the output is NaN.

    Returns
    -------
    np.ndarray
        Same shape as ``x``; finite ≥ 1e-3 where the window had enough
        finite values, NaN otherwise.

    Complexity: O(n · width) time, O(n · width) memory (via view).
    """
    arr = np.asarray(x, dtype=np.float64)
    n = arr.size
    out = np.full(n, np.nan, dtype=np.float64)
    if n == 0:
        return out
    if width < 1:
        raise ValueError(f"width must be >= 1, got {width}")
    half = width // 2
    if n < width:
        finite = arr[np.isfinite(arr)]
        if finite.size >= min_periods:
            med = float(np.median(finite))
            mad = float(np.median(np.abs(finite - med))) * 1.4826
            out[:] = max(mad, 1e-3)
        return out
    padded = np.concatenate([
        np.full(half, np.nan, dtype=np.float64),
        arr,
        np.full(width - 1 - half, np.nan, dtype=np.float64),
    ])
    windows = sliding_window_view(padded, width)  # (n, width)
    for i in range(n):
        w = windows[i]
        finite = w[np.isfinite(w)]
        if finite.size < min_periods:
            continue
        med = float(np.median(finite))
        mad = float(np.median(np.abs(finite - med))) * 1.4826
        out[i] = max(mad, 1e-3)
    return out


def _spectral_entropy_per_frame(spec: SpectrogramResult) -> np.ndarray:
    """Shannon entropy of the normalised in-band power spectrum per frame.

    ``H = −Σ p·ln(p) / ln(n_bins)`` with ``p = mag² / Σ mag²``.
    Returns values in [0, 1]; NaN for invalid frames.
    """
    n_frames = spec.mag.shape[0]
    out = np.full(n_frames, np.nan, dtype=np.float64)
    if spec.mag.shape[1] == 0:
        return out
    h_max = np.log(spec.mag.shape[1])
    if h_max <= 0:
        return out
    for i in range(n_frames):
        if not spec.frame_valid[i]:
            continue
        m2 = spec.mag[i] ** 2
        s = float(np.sum(m2))
        if s <= 0:
            continue
        p = m2 / s
        p = np.clip(p, 1e-30, None)
        h = float(-np.sum(p * np.log(p)))
        out[i] = max(0.0, min(1.0, h / h_max))
    return out


def _snr_per_frame(
    wide_spec: SpectrogramResult,
    narrow_spec: SpectrogramResult,
    raw_freq: np.ndarray,
    nominal_k: float,
    qcfg: "QualityConfigLike",
) -> np.ndarray:
    """SNR per frame in dB (see module docstring for the formula)."""
    n_frames = min(wide_spec.mag.shape[0], narrow_spec.mag.shape[0])
    out = np.full(n_frames, np.nan, dtype=np.float64)
    if n_frames == 0:
        return out
    freqs = wide_spec.freqs_hz
    res = narrow_spec.resolution_hz

    inner = qcfg.noise_band_inner_hz
    outer = qcfg.noise_band_outer_hz
    noise_mask = (
        ((freqs >= nominal_k - outer) & (freqs <= nominal_k - inner))
        | ((freqs >= nominal_k + inner) & (freqs <= nominal_k + outer))
    )
    if noise_mask.sum() < 1:
        return out

    for t in range(n_frames):
        if not wide_spec.frame_valid[t]:
            continue
        f_t = raw_freq[t]
        if not np.isfinite(f_t):
            continue
        m = wide_spec.mag[t]
        if not np.all(np.isfinite(m)):
            continue
        sig_mask = np.abs(freqs - f_t) <= 1.5 * res
        n_sig = int(sig_mask.sum())
        if n_sig == 0:
            continue
        p_sig = float(np.sum(m[sig_mask] ** 2))
        noise_psd = max(float(np.median(m[noise_mask] ** 2)), 1e-30)
        denom = noise_psd * float(n_sig)
        if denom <= 0:
            continue
        if p_sig <= 0:
            continue
        out[t] = 10.0 * np.log10(p_sig / denom)
    return out


class QualityConfigLike:  # structural type alias for clarity
    noise_band_inner_hz: float
    noise_band_outer_hz: float


# --------------------------------------------------------------------------- main entry
def extract_harmonic(
    x: np.ndarray,
    fs: float,
    k: int,
    cfg: ExtractionConfig,
    *,
    keep_narrowband: bool = True,
) -> HarmonicProduct:
    """Extract one harmonic's frequency-vs-time track from raw audio.

    Parameters
    ----------
    x : array_like
        1-D audio samples, float in [-1, 1] (any numeric dtype OK).
    fs : float
        Audio sample rate in Hz (> 0).
    k : int
        Harmonic number (>= 1).  Envelope centre = ``k · cfg.nominal_hz``.
    cfg : ExtractionConfig
        Full extraction configuration.
    keep_narrowband : bool, default True
        Retain the narrow-band work-rate signal in the output product
        (needed for B5 phase analysis and the dashboard spectrogram).

    Returns
    -------
    HarmonicProduct

    Raises
    ------
    ValueError
        If ``fs`` is too low for the harmonic:
        ``fs < 2.2 · (k · nominal_hz + band_half_width_hz)``.  Also if any
        downstream resampling / filtering step finds the input unfit.

    Notes
    -----
    ``sigma0_hz`` is a rolling-MAD heuristic (see module docstring), not a
    calibrated uncertainty.  ``peak_sharpness``/``peak_width_hz``/
    ``n_competing`` come from ``estimate_peaks`` on the narrow-band STFT
    and describe the **global in-band maximum**, not the Viterbi-tracked
    peak.  In practice these coincide for clean data.
    """
    arr = np.asarray(x, dtype=np.float64)
    if arr.ndim != 1:
        raise ValueError(f"x must be 1-D, got shape {arr.shape}")
    if arr.size < 2:
        raise ValueError("audio must contain >= 2 samples")
    if fs <= 0:
        raise ValueError(f"fs must be > 0, got {fs}")
    if k < 1:
        raise ValueError(f"k must be >= 1, got {k}")
    if not cfg.harmonics or k not in cfg.harmonics:
        # not an error per se; caller decides.  But fail loudly on config mismatch.
        pass

    nominal_k = float(k) * float(cfg.nominal_hz)
    band_lo = nominal_k - float(cfg.band_half_width_hz)
    band_hi = nominal_k + float(cfg.band_half_width_hz)
    min_fs = 2.2 * band_hi
    if fs < min_fs:
        raise ValueError(
            f"fs={fs} Hz too low for harmonic k={k} "
            f"(need fs >= {min_fs:.1f} Hz)"
        )

    # ---- conditioning
    x_dc = remove_dc(arr)
    try:
        y_wide, fs_work = to_work_rate(
            x_dc, fs, nominal_k, factor=float(cfg.work_fs_factor)
        )
    except ValueError as exc:
        raise ValueError(
            f"Cannot downsample for k={k} at fs={fs}: {exc}"
        ) from exc

    try:
        y_narrow = narrowband_filter(
            y_wide, fs_work,
            centre_hz=nominal_k,
            half_width_hz=float(cfg.band_half_width_hz),
            order=int(cfg.bandpass_order),
        )
    except ValueError as exc:
        raise ValueError(
            f"Narrow-band filter failed for k={k} at fs_work={fs_work}: {exc}"
        ) from exc

    # ---- narrow STFT (the tracked signal)
    narrow_spec = stft_frames(
        y_narrow, fs_work,
        window_s=float(cfg.window_s),
        hop_s=float(cfg.hop_s),
        zero_pad_factor=int(cfg.zero_pad_factor),
        f_lo=band_lo,
        f_hi=band_hi,
    )
    n_frames = narrow_spec.mag.shape[0]
    times_s = narrow_spec.times_s.copy()

    # ---- early exit if clip shorter than window
    if n_frames == 0:
        empty_f = np.empty(0, dtype=np.float64)
        empty_b = np.empty(0, dtype=bool)
        empty_i = np.empty(0, dtype=np.int64)
        logger.info(
            "extract_harmonic k=%d: clip too short for one window (fs=%g, N=%d)",
            k, fs, int(round(cfg.window_s * fs_work)),
        )
        return HarmonicProduct(
            k=int(k),
            work_fs_hz=float(fs_work),
            times_s=times_s,
            raw_freq_hz=empty_f,
            freq0_hz=empty_f.copy(),
            sigma0_hz=empty_f.copy(),
            snr_db=empty_f.copy(),
            peak_sharpness=empty_f.copy(),
            peak_width_hz=empty_f.copy(),
            n_competing=empty_i,
            valid=empty_b,
            track_cost=empty_f.copy(),
            narrowband=y_narrow if keep_narrowband else None,
            narrowband_fs_hz=float(fs_work) if keep_narrowband else None,
            spectral_entropy=empty_f.copy(),
        )

    # ---- candidates + tracking
    interpolate = (cfg.peak_interpolation == "parabolic_log")
    cands = candidate_peaks(
        narrow_spec,
        (band_lo, band_hi),
        n_max=int(cfg.n_candidate_peaks),
        interpolate=interpolate,
    )

    if cfg.tracking_method == "viterbi":
        raw_freq, track_cost = track_viterbi(
            cands,
            step_s=float(cfg.hop_s),
            harmonic=int(k),
            jump_sigma_hz_per_s=float(cfg.jump_sigma_hz_per_s),
            jump_lambda=float(cfg.jump_lambda),
        )
    elif cfg.tracking_method == "peak":
        raw_freq, track_cost = track_peak(cands)
    else:
        raise ValueError(f"Unknown tracking_method: {cfg.tracking_method!r}")

    freq0_raw = raw_freq / float(k)

    # ---- SNR from wide work-rate STFT
    wide_spec = stft_frames(
        y_wide, fs_work,
        window_s=float(cfg.window_s),
        hop_s=float(cfg.hop_s),
        zero_pad_factor=int(cfg.zero_pad_factor),
        f_lo=nominal_k - float(cfg.quality.noise_band_outer_hz),
        f_hi=nominal_k + float(cfg.quality.noise_band_outer_hz),
    )
    snr_db = _snr_per_frame(wide_spec, narrow_spec, raw_freq, nominal_k, cfg.quality)
    # Align to narrow_spec.n_frames (should match exactly for same window/hop)
    if snr_db.size != n_frames:
        tmp = np.full(n_frames, np.nan, dtype=np.float64)
        nn = min(n_frames, snr_db.size)
        tmp[:nn] = snr_db[:nn]
        snr_db = tmp

    # ---- σ₀ heuristic
    sigma0 = _rolling_mad_strict(freq0_raw, width=9, min_periods=3)

    # ---- peak statistics (global in-band max)
    peaks = estimate_peaks(narrow_spec, (band_lo, band_hi), interpolate=interpolate)

    # ---- spectral entropy
    spec_ent = _spectral_entropy_per_frame(narrow_spec)

    # ---- validity mask
    settle_s = settle_time_s(fs_work, band_lo, int(cfg.bandpass_order))
    duration_work_s = float(y_narrow.size) / fs_work
    frame_start = times_s - float(cfg.window_s) / 2.0
    frame_end = times_s + float(cfg.window_s) / 2.0
    inside_settle = (
        (frame_start > settle_s) & (frame_end < duration_work_s - settle_s)
    )

    at_edge = np.zeros(n_frames, dtype=bool)
    f_bins = narrow_spec.freqs_hz
    finite_track = np.isfinite(raw_freq)
    if f_bins.size > 0 and finite_track.any():
        f_valid = raw_freq[finite_track]
        idx = np.searchsorted(f_bins, f_valid)
        lo = np.clip(idx - 1, 0, f_bins.size - 1)
        hi = np.clip(idx, 0, f_bins.size - 1)
        d_lo = np.abs(f_valid - f_bins[lo])
        d_hi = np.abs(f_valid - f_bins[hi])
        nearest = np.where(d_lo <= d_hi, lo, hi)
        at_edge_valid = (nearest == 0) | (nearest == f_bins.size - 1)
        at_edge[finite_track] = at_edge_valid

    snr_floor = float(cfg.quality.snr_weak_db) - 3.0
    valid = (
        finite_track
        & ~at_edge
        & inside_settle
        & np.isfinite(snr_db)
        & (snr_db >= snr_floor)
    )

    raw_out = np.where(valid, raw_freq, np.nan)
    freq0_out = np.where(valid, freq0_raw, np.nan)

    logger.info(
        "extract_harmonic k=%d: fs_work=%.2f Hz, %d frames, valid=%.1f%%, "
        "median SNR=%.1f dB",
        k, fs_work, n_frames, 100.0 * float(valid.mean()),
        float(np.nanmedian(snr_db)) if np.any(np.isfinite(snr_db)) else float("nan"),
    )

    return HarmonicProduct(
        k=int(k),
        work_fs_hz=float(fs_work),
        times_s=times_s,
        raw_freq_hz=raw_out,
        freq0_hz=freq0_out,
        sigma0_hz=sigma0,
        snr_db=snr_db,
        peak_sharpness=peaks.sharpness.copy(),
        peak_width_hz=peaks.width_hz.copy(),
        n_competing=peaks.n_competing.astype(np.int64, copy=True),
        valid=valid,
        track_cost=track_cost.copy(),
        narrowband=y_narrow if keep_narrowband else None,
        narrowband_fs_hz=float(fs_work) if keep_narrowband else None,
        spectral_entropy=spec_ent,
    )
