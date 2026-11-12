"""Batch B2-D — reference signal processor.

Turns raw 12-bit ESP32 ADC blocks into two *independent* ENF traces:

  * estimator A — upward zero-crossings with sub-sample interpolation
  * estimator B — quadrature demodulation

Both are aggregated onto a uniform ``cfg.output_step_s`` grid (window
centres) with per-bin quality and within-bin scatter.  Health diagnostics
(``ReferenceHealthData``) summarise clipping, flatline, amplitude,
estimator disagreement, gaps and device resets.

Scientific rules enforced here:
  * Gaps are never bridged.  The waveform is split into contiguous
    segments; every filter and estimator runs per segment.  Settling
    margins of ``3 / (nominal - condition_half_width_hz)`` seconds are
    discarded at each segment edge.  Bins overlapping a gap (plus margin)
    are invalidated with ``valid=False`` and NaN frequency.
  * Every time value in the returned traces is on the ``t0_utc`` axis with
    ``t0_utc = floor(first_valid_sample_utc)``.
  * ``data_kind`` on both returned traces copies ``session.data_kind``.
"""
from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

import numpy as np
from scipy import signal, stats

from app.dsp.types import (
    FrequencyTrace,
    RawBlock,
    RawReferenceSession,
    TimeMapping,
)
from app.physics.config import ReferenceConfig

logger = logging.getLogger(__name__)


# ===========================================================================
# ReferenceHealthData  (B2 contract dataclass — plain, no pydantic)
# ===========================================================================
@dataclass
class ReferenceHealthData:
    """Diagnostic snapshot of a reference session (B2-D public contract)."""
    n_blocks: int = 0
    n_samples: int = 0
    clip_ratio: float = 0.0
    peak_to_peak_counts: Optional[float] = None
    flatline_fraction: float = 0.0
    noise_rms_counts: Optional[float] = None
    estimator_disagreement_rms_mhz: Optional[float] = None
    fs_nominal_hz: float = 0.0
    fs_est_hz: float = 0.0
    clock_uncertainty_ms: float = 0.0
    time_mapping_method: str = ""
    gaps: list[dict] = field(default_factory=list)
    resets: int = 0
    passed: bool = False
    warnings: list[str] = field(default_factory=list)


# ===========================================================================
# Small helpers
# ===========================================================================
def _parse_iso(s: str) -> datetime:
    s2 = s.replace("Z", "+00:00")
    dt = datetime.fromisoformat(s2)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _floor_to_second(dt: datetime) -> datetime:
    return dt.replace(microsecond=0)


def _mad_scale(x: np.ndarray) -> float:
    """Robust sigma = 1.4826 * MAD (Gaussian-consistent)."""
    x = np.asarray(x, dtype=np.float64)
    x = x[np.isfinite(x)]
    if x.size == 0:
        return 0.0
    med = float(np.median(x))
    mad = float(np.median(np.abs(x - med)))
    return 1.4826 * mad


def _nanmedian_smooth(x: np.ndarray, k: int) -> np.ndarray:
    """Centred running NaN-aware median; window ~k elements."""
    x = np.asarray(x, dtype=np.float64)
    if k <= 1 or x.size == 0:
        return x.copy()
    half = k // 2
    out = np.empty_like(x)
    for i in range(x.size):
        a = max(0, i - half)
        b = min(x.size, i + half + 1)
        w = x[a:b]
        w = w[np.isfinite(w)]
        out[i] = float(np.median(w)) if w.size else np.nan
    return out


# ===========================================================================
# Estimator A — zero crossings
# ===========================================================================
def zero_crossing_frequency(
    x: np.ndarray,
    fs: float,
    *,
    nominal_hz: float = 50.0,
) -> tuple[np.ndarray, np.ndarray]:
    """Upward zero-crossings of ``x`` with sub-sample interpolation.

    Parameters
    ----------
    x : 1-D float array
        Conditioned narrow-band signal (already filtered).
    fs : float
        Sampling rate in Hz.
    nominal_hz : float
        Used only to reject chatter cycles: a cycle whose implied frequency
        lies outside ``nominal_hz ± 5 Hz`` is marked NaN.

    Returns
    -------
    crossings_s : ndarray, shape (N,)
        Times of upward zero-crossings (seconds from x[0]).
    cycle_freq_hz : ndarray, shape (N-1,)
        Frequency of each cycle, ``1 / (crossings_s[i+1] - crossings_s[i])``,
        assigned to the cycle midpoint.  NaN where the cycle was rejected
        (chatter or out-of-band).  Same length as ``crossings_s`` minus one.

    Notes
    -----
    * Crossing times are interpolated linearly between the two straddling
      samples — never rounded to a sample index.  This is critical: with
      ``fs`` ~ 40x the signal frequency, rounding errors up to ½ sample per
      crossing dominate the per-cycle T.
    * Hysteresis of ±2 % of peak amplitude (Schmitt trigger) rejects chatter
      created by noise near zero.  A cycle is rejected if its span does not
      reach both ±hys.
    * Complexity: O(n) samples + O(N) crossings; the hysteresis check does a
      small array slice per crossing.
    """
    x = np.asarray(x, dtype=np.float64)
    if x.ndim != 1:
        raise ValueError(f"x must be 1-D, got shape {x.shape}")
    if x.size < 3:
        return np.array([], dtype=np.float64), np.array([], dtype=np.float64)
    if not np.isfinite(fs) or fs <= 0:
        raise ValueError(f"fs must be positive, got {fs}")
    if not np.isfinite(x).all():
        raise ValueError("x contains NaN/inf")

    peak = float(np.max(np.abs(x)))
    if peak <= 0.0:
        return np.array([], dtype=np.float64), np.array([], dtype=np.float64)
    hys = 0.02 * peak

    up = (x[:-1] < 0) & (x[1:] >= 0)
    idx = np.where(up)[0]
    if idx.size == 0:
        return np.array([], dtype=np.float64), np.array([], dtype=np.float64)

    x0 = x[idx]
    x1 = x[idx + 1]
    denom = x1 - x0
    frac = np.zeros_like(x0)
    ok = denom != 0
    frac[ok] = -x0[ok] / denom[ok]
    crossings_s = (idx.astype(np.float64) + frac) / fs

    if crossings_s.size < 2:
        return crossings_s, np.array([], dtype=np.float64)

    T = np.diff(crossings_s)
    with np.errstate(divide="ignore", invalid="ignore"):
        f = np.where(T > 0, 1.0 / T, np.nan)

    keep = np.ones(T.size, dtype=bool)
    for i in range(T.size):
        a = int(idx[i])
        b = int(idx[i + 1]) + 1
        if b - a < 2:
            keep[i] = False
            continue
        w = x[a:b]
        if w.max() < hys or w.min() > -hys:
            keep[i] = False

    band_ok = np.isfinite(f) & (np.abs(f - nominal_hz) <= 5.0)
    cycle_freq_hz = np.where(keep & band_ok, f, np.nan)
    return crossings_s, cycle_freq_hz


# ===========================================================================
# Estimator B — quadrature demodulation
# ===========================================================================
def quadrature_frequency(
    x: np.ndarray,
    fs: float,
    *,
    nominal_hz: float = 50.0,
    lowpass_hz: float = 2.0,
) -> np.ndarray:
    """Instantaneous frequency via quadrature demodulation.

    Mixes ``x`` down by ``exp(-j2π nominal_hz t)``, low-passes the complex
    envelope (zero-phase Butterworth order 4), unwraps the angle and takes
    a central-difference derivative.  Returns ``nominal_hz + (1/2π)·dφ/dt``.

    Same length as ``x``.  Because the filter has a long impulse response
    for ``lowpass_hz << fs/2``, the padlen is set explicitly to
    ``6·fs / (2π·lowpass_hz)`` and the caller is expected to discard a
    settling margin of ≥ ~5/(2π·lowpass_hz) s at each segment edge.

    Complexity: O(n log n) from ``sosfiltfilt`` (which is O(n)).
    """
    x = np.asarray(x, dtype=np.float64)
    if x.ndim != 1:
        raise ValueError(f"x must be 1-D, got shape {x.shape}")
    if x.size == 0:
        return np.array([], dtype=np.float64)
    if not np.isfinite(fs) or fs <= 0:
        raise ValueError(f"fs must be positive, got {fs}")
    if not (0.0 < lowpass_hz < fs / 2.0):
        raise ValueError(f"lowpass_hz={lowpass_hz} must be in (0, fs/2={fs/2})")
    if not (0.0 < nominal_hz < fs / 2.0):
        raise ValueError(f"nominal_hz={nominal_hz} must be in (0, fs/2)")

    n = x.size
    t = np.arange(n, dtype=np.float64) / fs
    z = x * np.exp(-1j * 2.0 * np.pi * nominal_hz * t)

    sos = signal.butter(4, lowpass_hz, btype="low", fs=fs, output="sos")
    padlen = max(3 * (2 * len(sos) + 1),
                 int(6.0 * fs / (2.0 * np.pi * lowpass_hz)))
    padlen = min(padlen, n - 1)
    if padlen < 1:
        return np.full(n, np.nan)

    # Filter real/imag separately to avoid any complex-path edge cases.
    zr = signal.sosfiltfilt(sos, z.real, padlen=padlen)
    zi = signal.sosfiltfilt(sos, z.imag, padlen=padlen)
    zf = zr + 1j * zi

    phi = np.unwrap(np.angle(zf))
    if n < 3:
        return np.full(n, np.nan)
    dphi = np.empty(n, dtype=np.float64)
    dphi[1:-1] = (phi[2:] - phi[:-2]) * 0.5 * fs
    dphi[0] = (phi[1] - phi[0]) * fs
    dphi[-1] = (phi[-1] - phi[-2]) * fs
    return nominal_hz + dphi / (2.0 * np.pi)


# ===========================================================================
# Time mapping
# ===========================================================================
def _split_reset_epochs(blocks: list[RawBlock]) -> list[list[RawBlock]]:
    """Partition blocks at device-reset boundaries (flag bit 4)."""
    epochs: list[list[RawBlock]] = []
    cur: list[RawBlock] = []
    for b in blocks:
        if (b.flags & 4) and cur:
            epochs.append(cur)
            cur = []
        cur.append(b)
    if cur:
        epochs.append(cur)
    return epochs or [blocks] if blocks else []


def _regress_fs(
    use_blocks: list[RawBlock],
    method: str,
    fs_nominal: float,
) -> tuple[float, float, list[str]]:
    """Robust (Theil–Sen) regression of sample_index_end vs time.

    Returns ``(fs_est_hz, residual_rms_ms, warnings)``.
    ``method == "ticks_us"`` → x = ticks_us_end / 1e6 (seconds).
    ``method == "host_utc"`` → x = host_utc_ns / 1e9 (seconds).
    """
    warns: list[str] = []
    xs: list[float] = []
    ys: list[float] = []
    if method == "ticks_us":
        for b in use_blocks:
            if b.ticks_us_end is None:
                continue
            xs.append(b.ticks_us_end / 1e6)
            ys.append(float(b.sample_index + b.n_samples - 1))
    elif method == "host_utc":
        for b in use_blocks:
            if b.host_utc_ns is None:
                continue
            xs.append(b.host_utc_ns / 1e9)
            ys.append(float(b.sample_index + b.n_samples - 1))
    else:
        raise ValueError(f"unknown regression method {method!r}")

    if len(xs) < 2:
        warns.append(f"regression on {len(xs)} point(s) unavailable — nominal fs")
        return float(fs_nominal), 0.0, warns

    xa = np.asarray(xs, dtype=np.float64)
    ya = np.asarray(ys, dtype=np.float64)
    slope, intercept, _, _ = stats.theilslopes(ya, xa)
    if not np.isfinite(slope) or slope <= 0:
        warns.append("non-positive regression slope — nominal fs")
        return float(fs_nominal), 0.0, warns

    resid_samples = ya - (intercept + slope * xa)
    resid_rms_ms = float(np.sqrt(np.mean(resid_samples ** 2)) / slope * 1000.0)
    return float(slope), resid_rms_ms, warns


def estimate_time_mapping(
    session: RawReferenceSession, cfg: ReferenceConfig
) -> TimeMapping:
    """Estimate ``fs_est_hz`` and ``anchor_utc`` for a raw session.

    Method auto-detection: use ``ticks_us`` if ≥80 % of blocks carry
    non-null ticks, else ``host_utc`` if ≥80 % carry ``host_utc_ns``, else
    fall back to ``nominal`` with a +1000 ms uncertainty penalty.

    Resets (flag bit 4) split the session into epochs; the regression is
    fitted on the longest epoch (by sample count).  ``anchor_utc`` is the
    robust median of ``host_utc_s_end − (sample_index_end − anchor_idx)/fs_est``
    over the longest epoch; arrival-latency jitter is folded into the
    uncertainty budget:

        uncertainty_ms = max(clock_uncertainty_ms,
                             1.5 · 1.4826 · MAD(offsets) · 1000)

    This is a *budget*, not a calibrated error — the returned TimeMapping's
    ``method`` string is used by callers to tag the trace as
    ``precision_claim = "not_validated"``.
    """
    manifest = session.manifest or {}
    fs_nominal = float(manifest.get("fs_nominal_hz", 2000.0))
    clock_unc = float(manifest.get("clock_uncertainty_ms", 0.0))
    anchor_idx_manifest = int(manifest.get("anchor_sample_index", 0))
    anchor_str = manifest.get("anchor_utc") or manifest.get("start_utc")
    anchor_utc_manifest = (_parse_iso(anchor_str) if anchor_str
                           else datetime.now(timezone.utc))

    blocks = sorted(session.blocks, key=lambda b: b.seq)
    n_blocks = len(blocks)
    if n_blocks == 0:
        return TimeMapping(
            fs_nominal_hz=fs_nominal, fs_est_hz=fs_nominal,
            anchor_sample_index=anchor_idx_manifest,
            anchor_utc=anchor_utc_manifest,
            uncertainty_ms=clock_unc + 1000.0,
            residual_rms_ms=0.0, method="nominal_only",
        )

    n_ticks = sum(1 for b in blocks
                  if b.ticks_us_start is not None and b.ticks_us_end is not None)
    n_host = sum(1 for b in blocks if b.host_utc_ns is not None)

    method = cfg.time_mapping_method
    if method == "auto":
        if n_ticks >= 0.8 * n_blocks:
            method = "ticks_us"
        elif n_host >= 0.8 * n_blocks:
            method = "host_utc"
        else:
            method = "nominal"

    epochs = _split_reset_epochs(blocks)

    def epoch_len(ep: list[RawBlock]) -> int:
        return sum(b.n_samples for b in ep)

    longest = max(epochs, key=epoch_len)

    residual_rms_ms = 0.0
    uncertainty_ms = clock_unc
    anchor_utc = anchor_utc_manifest

    if method in ("ticks_us", "host_utc"):
        fs_est, residual_rms_ms, _w = _regress_fs(longest, method, fs_nominal)
        offsets: list[float] = []
        for b in longest:
            if b.host_utc_ns is None:
                continue
            n_end = b.sample_index + b.n_samples - 1
            t_end_s = b.host_utc_ns / 1e9
            offsets.append(t_end_s - (n_end - anchor_idx_manifest) / fs_est)
        if offsets:
            offs = np.asarray(offsets, dtype=np.float64)
            med = float(np.median(offs))
            anchor_utc = datetime.fromtimestamp(med, tz=timezone.utc)
            uncertainty_ms = max(clock_unc, 1.5 * _mad_scale(offs) * 1000.0)
        else:
            uncertainty_ms = clock_unc + 1000.0
    else:
        fs_est = fs_nominal
        uncertainty_ms = clock_unc + 1000.0
        method = "nominal"

    return TimeMapping(
        fs_nominal_hz=fs_nominal,
        fs_est_hz=float(fs_est),
        anchor_sample_index=anchor_idx_manifest,
        anchor_utc=anchor_utc,
        uncertainty_ms=float(uncertainty_ms),
        residual_rms_ms=float(residual_rms_ms),
        method="nominal_only" if method == "nominal" else method,
    )


# ===========================================================================
# Segmentation
# ===========================================================================
def _extract_segments(
    blocks: list[RawBlock], samples: np.ndarray
) -> list[tuple[np.ndarray, np.ndarray]]:
    """Return contiguous, valid segments as ``(sample_indices, sample_values)``.

    A segment is broken by:
      * a block whose flag has bit 0 set (overrun / dropped samples), or
      * a jump in ``sample_index`` between consecutive valid blocks.
    The returned sample_indices are the *logical* indices (with gaps preserved);
    the sample_values are copies (never views) of the ADC counts.
    """
    sorted_blocks = sorted(blocks, key=lambda b: b.sample_index)
    segments: list[tuple[np.ndarray, np.ndarray]] = []
    cur: list[tuple[int, int, int]] = []  # (start_idx, n_samples, offset_in_bin)
    prev_end: Optional[int] = None

    def flush() -> None:
        if not cur:
            return
        idxs: list[np.ndarray] = []
        vals: list[np.ndarray] = []
        for (start_idx, n_s, off) in cur:
            idxs.append(np.arange(start_idx, start_idx + n_s, dtype=np.int64))
            vals.append(samples[off:off + n_s].astype(np.int32, copy=True))
        segments.append((np.concatenate(idxs), np.concatenate(vals)))

    for b in sorted_blocks:
        if b.flags & 1:  # overrun
            flush()
            cur = []
            prev_end = None
            continue
        if prev_end is not None and b.sample_index != prev_end + 1:
            flush()
            cur = []
        cur.append((b.sample_index, b.n_samples, b.offset_samples))
        prev_end = b.sample_index + b.n_samples - 1
    flush()
    return segments


def _compute_gaps(
    blocks: list[RawBlock],
    t_abs_of,
) -> list[dict]:
    """List explicit gaps (seconds relative to t0_utc)."""
    sorted_blocks = sorted(blocks, key=lambda b: b.sample_index)
    raw: list[tuple[int, int, str]] = []
    prev_end: Optional[int] = None
    for b in sorted_blocks:
        if b.flags & 1:
            raw.append((b.sample_index, b.sample_index + b.n_samples - 1, "overrun"))
            continue
        if prev_end is not None and b.sample_index > prev_end + 1:
            raw.append((prev_end + 1, b.sample_index - 1, "missing_samples"))
        prev_end = b.sample_index + b.n_samples - 1
    gaps: list[dict] = []
    for (s_idx, e_idx, reason) in raw:
        start_t = float(t_abs_of(np.array([s_idx], dtype=np.int64))[0])
        end_t = float(t_abs_of(np.array([e_idx], dtype=np.int64))[0])
        gaps.append({"start_s": start_t, "end_s": end_t, "reason": reason})
    return gaps


# ===========================================================================
# Binning
# ===========================================================================
def _bin_stats(
    times: np.ndarray, values: np.ndarray, n_bins: int, step: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Bin ``values`` (sampled at ``times``) into ``n_bins`` of width ``step``.

    Bin n covers ``[n*step, (n+1)*step)``.  Returns (mean, count, std_ddof1).
    """
    if n_bins == 0 or times.size == 0:
        return (np.full(n_bins, np.nan),
                np.zeros(n_bins, dtype=np.int64),
                np.full(n_bins, np.nan))
    bin_idx = np.floor(times / step).astype(np.int64)
    ok = (bin_idx >= 0) & (bin_idx < n_bins) & np.isfinite(values)
    bin_idx = bin_idx[ok]
    values = values[ok]
    means = np.full(n_bins, np.nan)
    counts = np.zeros(n_bins, dtype=np.int64)
    stds = np.full(n_bins, np.nan)
    if bin_idx.size == 0:
        return means, counts, stds
    order = np.argsort(bin_idx, kind="stable")
    bi = bin_idx[order]
    v = values[order]
    boundaries = np.concatenate(
        [[0], np.flatnonzero(np.diff(bi)) + 1, [bi.size]]
    )
    for s, e in zip(boundaries[:-1], boundaries[1:]):
        b = int(bi[s])
        seg = v[s:e]
        counts[b] = seg.size
        means[b] = float(seg.mean())
        if seg.size > 1:
            stds[b] = float(seg.std(ddof=1))
    return means, counts, stds


# ===========================================================================
# Health diagnostics
# ===========================================================================
def _build_health(
    session: RawReferenceSession,
    cfg: ReferenceConfig,
    mapping: TimeMapping,
    gaps: list[dict],
    disagreement_rms_mhz: Optional[float],
    warnings: list[str],
) -> ReferenceHealthData:
    samples = session.samples
    n_samples = int(samples.size)
    n_blocks = len(session.blocks)

    # clip ratio (samples at extreme counts)
    if n_samples > 0:
        lo, hi = int(cfg.clip_low_counts), int(cfg.clip_high_counts)
        s32 = samples.astype(np.int32, copy=False)
        extreme = (s32 <= lo) | (s32 >= hi)
        clip_ratio = float(extreme.mean())
    else:
        clip_ratio = 0.0

    # flatline / peak-to-peak in 1-s windows
    fs_est = float(mapping.fs_est_hz)
    win = max(1, int(round(fs_est * 1.0)))
    n_win = n_samples // win if win > 0 else 0
    flatline_fraction = 0.0
    peak_to_peak: Optional[float] = None
    if n_win > 0:
        w = samples[:n_win * win].reshape(n_win, win).astype(np.float64)
        stds = w.std(axis=1)
        pts = w.max(axis=1) - w.min(axis=1)
        flatline_fraction = float(np.mean(stds < cfg.flatline_std_counts))
        peak_to_peak = float(np.median(pts))

    # noise floor: std of first difference / sqrt(2), per block
    noise_estimates: list[float] = []
    for b in session.blocks:
        if b.flags & 1:
            continue
        seg = samples[b.offset_samples:b.offset_samples + b.n_samples].astype(np.float64)
        if seg.size < 10:
            continue
        d = np.diff(seg)
        noise_estimates.append(float(np.std(d) / np.sqrt(2.0)))
    noise_rms = float(np.median(noise_estimates)) if noise_estimates else None

    resets = sum(1 for b in session.blocks if b.flags & 4)

    if clip_ratio > cfg.max_clip_ratio:
        warnings.append(
            f"Clipping suspected: clip_ratio={clip_ratio:.4f} > {cfg.max_clip_ratio}"
        )
    if any(b.flags & 2 for b in session.blocks):
        warnings.append("Some blocks flagged as clip-suspected (flag bit 2)")
    if peak_to_peak is not None and peak_to_peak < cfg.min_peak_to_peak_counts:
        warnings.append(
            f"Low signal amplitude: peak-to-peak {peak_to_peak:.1f} counts "
            f"< {cfg.min_peak_to_peak_counts}"
        )
    if flatline_fraction >= 0.05:
        warnings.append(
            f"Flatline fraction {flatline_fraction:.3f} >= 0.05"
        )
    if resets:
        warnings.append(
            f"{resets} device reset(s) detected; fs estimation uses the "
            f"longest epoch"
        )
    if disagreement_rms_mhz is not None and \
       disagreement_rms_mhz > cfg.estimator_disagreement_max_mhz:
        warnings.append(
            f"Estimator disagreement RMS {disagreement_rms_mhz:.2f} mHz "
            f"> {cfg.estimator_disagreement_max_mhz} mHz"
        )

    passed = (
        clip_ratio <= cfg.max_clip_ratio
        and flatline_fraction < 0.05
        and (peak_to_peak is None or peak_to_peak >= cfg.min_peak_to_peak_counts)
        and (disagreement_rms_mhz is None
             or disagreement_rms_mhz <= cfg.estimator_disagreement_max_mhz)
    )

    return ReferenceHealthData(
        n_blocks=n_blocks,
        n_samples=n_samples,
        clip_ratio=float(clip_ratio),
        peak_to_peak_counts=peak_to_peak,
        flatline_fraction=float(flatline_fraction),
        noise_rms_counts=noise_rms,
        estimator_disagreement_rms_mhz=disagreement_rms_mhz,
        fs_nominal_hz=float(mapping.fs_nominal_hz),
        fs_est_hz=fs_est,
        clock_uncertainty_ms=float(mapping.uncertainty_ms),
        time_mapping_method=str(mapping.method),
        gaps=gaps,
        resets=resets,
        passed=bool(passed),
        warnings=warnings,
    )


# ===========================================================================
# Empty-session fallback
# ===========================================================================
def _empty_pair(
    cfg: ReferenceConfig,
    data_kind: str,
    mapping: TimeMapping,
    session: RawReferenceSession,
) -> tuple[FrequencyTrace, FrequencyTrace, ReferenceHealthData]:
    step = float(cfg.output_step_s)

    def _empty(estimator: str) -> FrequencyTrace:
        return FrequencyTrace(
            kind="reference",
            t_s=np.array([], dtype=np.float64),
            freq_hz=np.array([], dtype=np.float64),
            sigma_hz=np.array([], dtype=np.float64),
            quality=np.array([], dtype=np.float64),
            valid=np.array([], dtype=bool),
            step_s=step,
            t0_utc=None,
            harmonic=1,
            data_kind=data_kind,
            meta={
                "estimator": estimator,
                "source_kind": "synthetic" if data_kind == "synthetic" else "measured_raw",
                "note": "no usable segments",
                "precision_claim": "not_validated",
            },
        )

    warnings: list[str] = ["No usable segments — empty trace"]
    health = _build_health(session, cfg, mapping, [], None, warnings)
    return _empty("A"), _empty("B"), health


# ===========================================================================
# Main pipeline
# ===========================================================================
def process_reference_raw(
    session: RawReferenceSession,
    cfg: ReferenceConfig,
) -> tuple[FrequencyTrace, FrequencyTrace, ReferenceHealthData]:
    """Turn a RawReferenceSession into two grid traces + health.

    Returns ``(trace_A, trace_B, health)``.  Both traces share an identical
    grid (same t_s, t0_utc, step_s) and are on ``kind = "reference"``.
    ``data_kind`` is copied from the session.
    """
    manifest = session.manifest or {}
    fs_nominal_manifest = float(manifest.get("fs_nominal_hz", 2000.0))
    data_kind = session.data_kind

    mapping = estimate_time_mapping(session, cfg)
    fs_est = float(mapping.fs_est_hz)

    segments = _extract_segments(session.blocks, session.samples)
    if not segments:
        return _empty_pair(cfg, data_kind, mapping, session)

    # t0_utc: floor-to-second of the first valid sample's UTC time.
    first_idx = int(segments[0][0][0])
    t0_utc = _floor_to_second(mapping.sample_to_utc(first_idx))
    anchor_offset_s = (mapping.anchor_utc - t0_utc).total_seconds()

    def t_abs_of(sample_indices: np.ndarray) -> np.ndarray:
        return anchor_offset_s + (
            np.asarray(sample_indices, dtype=np.float64)
            - mapping.anchor_sample_index
        ) / fs_est

    # Band-pass / settle margins
    band_lo = float(cfg.nominal_hz - cfg.condition_half_width_hz)
    band_hi = float(cfg.nominal_hz + cfg.condition_half_width_hz)
    if band_lo <= 0.0:
        raise ValueError(f"condition band lower edge {band_lo} must be > 0")
    if fs_est < 4.0 * band_hi:
        raise ValueError(
            f"fs_est={fs_est} Hz too low for band [{band_lo}, {band_hi}]"
        )
    settle_A_s = 3.0 / band_lo
    settle_B_s = max(settle_A_s, 5.0 / (2.0 * np.pi * 2.0))

    # Accumulate estimator outputs across segments
    A_mids: list[np.ndarray] = []
    A_freqs: list[np.ndarray] = []
    B_times: list[np.ndarray] = []
    B_freqs: list[np.ndarray] = []

    for seg_idx, seg_vals in segments:
        n = seg_vals.size
        if n < max(32, 8 * cfg.condition_order + 16):
            continue
        x = seg_vals.astype(np.float64) - float(np.median(seg_vals))

        sos = signal.butter(
            cfg.condition_order, [band_lo, band_hi],
            btype="band", fs=fs_est, output="sos",
        )
        padlen = 3 * (2 * len(sos) + 1)
        if n <= padlen:
            continue
        xc = signal.sosfiltfilt(sos, x, padlen=padlen)

        t_abs = t_abs_of(seg_idx)
        seg_t0 = float(t_abs[0])
        seg_t1 = float(t_abs[-1])

        # --- Estimator A ---
        crossings, cycle_f = zero_crossing_frequency(
            xc, fs_est, nominal_hz=cfg.nominal_hz
        )
        if crossings.size >= 2 and cycle_f.size >= 1:
            mids = (crossings[:-1] + crossings[1:]) * 0.5 + seg_t0
            freqs = cycle_f
            if cfg.zc_median_cycles > 1:
                freqs = _nanmedian_smooth(freqs, int(cfg.zc_median_cycles))
            m = (
                (mids >= seg_t0 + settle_A_s)
                & (mids <= seg_t1 - settle_A_s)
                & np.isfinite(freqs)
            )
            if m.any():
                A_mids.append(mids[m])
                A_freqs.append(freqs[m])

        # --- Estimator B ---
        f_inst = quadrature_frequency(
            xc, fs_est, nominal_hz=cfg.nominal_hz, lowpass_hz=2.0
        )
        m = (
            (t_abs >= seg_t0 + settle_B_s)
            & (t_abs <= seg_t1 - settle_B_s)
            & np.isfinite(f_inst)
        )
        if m.any():
            B_times.append(t_abs[m])
            B_freqs.append(f_inst[m])

    A_times_arr = np.concatenate(A_mids) if A_mids else np.array([], dtype=np.float64)
    A_vals_arr = np.concatenate(A_freqs) if A_freqs else np.array([], dtype=np.float64)
    B_times_arr = np.concatenate(B_times) if B_times else np.array([], dtype=np.float64)
    B_vals_arr = np.concatenate(B_freqs) if B_freqs else np.array([], dtype=np.float64)

    # --- Build grid ---
    step = float(cfg.output_step_s)
    t_max = 0.0
    if A_times_arr.size:
        t_max = max(t_max, float(A_times_arr.max()))
    if B_times_arr.size:
        t_max = max(t_max, float(B_times_arr.max()))
    if t_max > 0.0 or A_times_arr.size or B_times_arr.size:
        n_bins = int(math.floor(t_max / step)) + 1
    else:
        n_bins = 0
    t_s = (np.arange(n_bins, dtype=np.float64) + 0.5) * step

    A_mean, A_cnt, A_std = _bin_stats(A_times_arr, A_vals_arr, n_bins, step)
    B_mean, B_cnt, B_std = _bin_stats(B_times_arr, B_vals_arr, n_bins, step)

    # --- Validity per estimator ---
    A_valid = (A_cnt >= int(cfg.min_cycles_per_bin)) & np.isfinite(A_mean)
    min_B_samples = 0.5 * step * fs_est
    B_valid = (B_cnt >= min_B_samples) & np.isfinite(B_mean)

    # --- Disagreement + outlier invalidation ---
    both = A_valid & B_valid
    disagreement_rms_mhz: Optional[float] = None
    if both.any():
        dis = A_mean[both] - B_mean[both]
        disagreement_rms_mhz = float(np.sqrt(np.mean(dis ** 2)) * 1000.0)
        scale_hz = _mad_scale(dis)
        if scale_hz > 0:
            outlier = np.zeros(n_bins, dtype=bool)
            outlier[np.flatnonzero(both)] = np.abs(dis) > 5.0 * scale_hz
            A_valid = A_valid & ~outlier
            B_valid = B_valid & ~outlier

    # --- Invalidate bins around gaps (with settle margins) ---
    gaps = _compute_gaps(session.blocks, t_abs_of)
    if gaps and n_bins > 0:
        edges = np.arange(n_bins + 1, dtype=np.float64) * step
        for g in gaps:
            gs = g["start_s"] - settle_A_s
            ge = g["end_s"] + settle_A_s
            overlap = (edges[:-1] < ge) & (edges[1:] > gs)
            A_valid = A_valid & ~overlap
            B_valid = B_valid & ~overlap

    # --- Per-bin quality ---
    A_quality = np.zeros(n_bins, dtype=np.float64)
    B_quality = np.zeros(n_bins, dtype=np.float64)
    if both.any():
        q_thresh = 5.0 * float(cfg.estimator_disagreement_max_mhz) / 1000.0
        if q_thresh > 0:
            diff = np.abs(A_mean - B_mean)
            q = np.clip(1.0 - diff / q_thresh, 0.0, 1.0)
            A_quality[both] = q[both]
            B_quality[both] = q[both]
    only_A = A_valid & ~B_valid
    only_B = B_valid & ~A_valid
    A_quality[only_A] = 1.0
    B_quality[only_B] = 1.0

    def _sigma(std: np.ndarray, cnt: np.ndarray, valid: np.ndarray) -> np.ndarray:
        s = np.full(n_bins, np.nan, dtype=np.float64)
        m = valid & (cnt >= 2) & np.isfinite(std)
        if m.any():
            s[m] = std[m] / np.sqrt(cnt[m].astype(np.float64))
        return s

    A_sigma = _sigma(A_std, A_cnt, A_valid)
    B_sigma = _sigma(B_std, B_cnt, B_valid)

    # --- Warnings ---
    warnings: list[str] = []

    # --- Traces ---
    common_meta = {
        "source_kind": "synthetic" if data_kind == "synthetic" else "measured_raw",
        "time_mapping": {
            "method": str(mapping.method),
            "fs_est_hz": float(fs_est),
            "uncertainty_ms": float(mapping.uncertainty_ms),
            "residual_rms_ms": float(mapping.residual_rms_ms),
        },
        "calibration_id": manifest.get("calibration_id"),
        "precision_claim": "not_validated",
    }
    A_trace = FrequencyTrace(
        kind="reference",
        t_s=t_s.copy(),
        freq_hz=np.where(A_valid, A_mean, np.nan),
        sigma_hz=A_sigma,
        quality=A_quality,
        valid=A_valid,
        step_s=step,
        t0_utc=t0_utc,
        harmonic=1,
        data_kind=data_kind,
        meta={**common_meta, "estimator": "A"},
    )
    B_trace = FrequencyTrace(
        kind="reference",
        t_s=t_s.copy(),
        freq_hz=np.where(B_valid, B_mean, np.nan),
        sigma_hz=B_sigma,
        quality=B_quality,
        valid=B_valid,
        step_s=step,
        t0_utc=t0_utc,
        harmonic=1,
        data_kind=data_kind,
        meta={**common_meta, "estimator": "B"},
    )

    health = _build_health(
        session, cfg, mapping, gaps, disagreement_rms_mhz, warnings
    )
    return A_trace, B_trace, health
