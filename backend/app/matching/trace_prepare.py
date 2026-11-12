"""SAMAY trace preparation for matching (CONTRACT v1.0, batch B4-Q).

Turns a FrequencyTrace into a mask-aligned, detrended (and optionally
standardised) deviation series ready for correlation. NEVER interpolates,
NEVER bridges gaps: invalid samples stay invalid and their values are 0.0
(always consult ``mask``, never trust values where mask is False).

Units: values are Hz deviations from cfg.nominal_hz (dimensionless if
standardised); step_s seconds; t_first_s seconds relative to t0_utc.

MatchConfig is consumed structurally via the attributes named in the B4-Q
spec (step_s, nominal_hz, detrend, detrend_window_s, standardize); the type
annotation resolves to the contract MatchConfig for type checkers only, so
this module has no runtime dependency on B3's config module.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

import numpy as np

from app.dsp.types import FrequencyTrace

if TYPE_CHECKING:  # pragma: no cover - typing only, no runtime import
    from app.matching.types import MatchConfig

__all__ = ["PreparedTrace", "prepare_trace"]

_DETREND_MODES = ("none", "mean", "linear", "moving_mean")
_STD_FLOOR = 1e-12


@dataclass
class PreparedTrace:
    values: np.ndarray    # float64; invalid positions are 0.0 — ALWAYS use mask
    mask: np.ndarray      # bool, True = valid sample
    step_s: float
    t0_utc: datetime | None
    t_first_s: float      # t_s[0] of the source trace (0.0 for an empty trace)
    n: int
    degenerate: bool      # < 2 valid samples, or zero variance after detrending
    info: dict            # detrend/standardize/mean/std/n_valid/valid_fraction (+extras)


def _linear_detrend(x: np.ndarray, mask: np.ndarray) -> np.ndarray:
    """Least-squares line over valid samples vs full-grid index; subtract it."""
    n_valid = int(mask.sum())
    if n_valid == 0:
        return x
    idx = np.flatnonzero(mask).astype(np.float64)
    xv = x[mask]
    if n_valid == 1:
        out = x.copy()
        out[mask] = xv - xv[0]  # single point -> 0; flagged degenerate anyway
        return out
    design = np.column_stack((idx, np.ones_like(idx)))
    coef, *_ = np.linalg.lstsq(design, xv, rcond=None)
    trend = coef[0] * np.arange(x.size, dtype=np.float64) + coef[1]
    return x - trend


def _moving_mean_detrend(
    x: np.ndarray, mask: np.ndarray, window_samples: int
) -> tuple[np.ndarray, np.ndarray]:
    """NaN-aware centred moving mean via cumulative sums over valid samples.

    Window for index i: [i - (W-1)//2, i + W//2] inclusive (W samples, clipped
    at the trace ends). Only valid samples contribute; where the window holds
    no valid sample the point becomes invalid. O(n), no per-sample loops.
    """
    n = x.size
    left = (window_samples - 1) // 2
    right = window_samples // 2
    y = np.where(mask, x, 0.0)
    csum = np.concatenate(([0.0], np.cumsum(y)))
    ccnt = np.concatenate(([0], np.cumsum(mask.astype(np.int64))))
    i = np.arange(n)
    lo = np.maximum(i - left, 0)
    hi = np.minimum(i + right, n - 1)
    wsum = csum[hi + 1] - csum[lo]
    wcnt = ccnt[hi + 1] - ccnt[lo]
    with np.errstate(invalid="ignore", divide="ignore"):
        trend = np.where(wcnt > 0, wsum / np.maximum(wcnt, 1), np.nan)
    return x - trend, mask & (wcnt > 0)


def prepare_trace(trace: FrequencyTrace, cfg: "MatchConfig") -> PreparedTrace:
    """Prepare a trace for matching. Steps, in order:

    1. Grid check: |trace.step_s - cfg.step_s| < 1e-9 else ValueError; t_s must
       be uniformly spaced within 1e-6*step (a missing-row jump is a ValueError
       — gaps must be valid=False rows, never skipped rows).
    2. Deviation f - cfg.nominal_hz, valid samples only.
    3. Detrend per cfg.detrend: none | mean | linear | moving_mean
       (window = round(detrend_window_s / step_s) samples, min 1).
    4. If cfg.standardize: divide by std (ddof=0) of valid detrended samples;
       std <= 1e-12 => degenerate, no division.
    5. Invalid positions set to 0.0. No interpolation anywhere.

    Edge cases: empty trace => degenerate, n=0, t_first_s=0.0; all-invalid =>
    degenerate; single valid sample => degenerate. The input trace is never
    mutated. info records every choice plus mean/std (pre-standardisation),
    n_valid (post-detrend) and valid_fraction.
    """
    step = float(cfg.step_s)
    if not np.isfinite(step) or step <= 0:
        raise ValueError(f"MatchConfig.step_s must be > 0, got {cfg.step_s!r}")
    if abs(float(trace.step_s) - step) >= 1e-9:
        raise ValueError("trace step does not match MatchConfig.step_s; resample first")
    mode = cfg.detrend
    if mode not in _DETREND_MODES:
        raise ValueError(f"unknown detrend mode {mode!r} (allowed: {_DETREND_MODES})")
    nominal = float(cfg.nominal_hz)
    if not np.isfinite(nominal):
        raise ValueError(f"MatchConfig.nominal_hz must be finite, got {cfg.nominal_hz!r}")

    t_s = np.asarray(trace.t_s, dtype=np.float64)
    freq = np.asarray(trace.freq_hz, dtype=np.float64)
    n = int(t_s.size)
    if n >= 2:
        d = np.diff(t_s)
        if np.any(~np.isfinite(d)) or np.any(np.abs(d - step) > 1e-6 * step):
            raise ValueError(
                "trace t_s is not uniformly spaced; gaps must be represented as "
                "valid=False rows, never as skipped rows"
            )
    t_first_s = float(t_s[0]) if n else 0.0

    # Deviation; a sample is usable only if flagged valid AND finite.
    mask = np.asarray(trace.valid, dtype=bool).copy() & np.isfinite(freq)
    x = freq - nominal  # new array; input untouched

    window_samples: int | None = None
    if n:
        if mode == "mean":
            if mask.any():
                x = x - float(x[mask].mean())
        elif mode == "linear":
            x = _linear_detrend(x, mask)
        elif mode == "moving_mean":
            win_s = float(cfg.detrend_window_s)
            if not np.isfinite(win_s) or win_s <= 0:
                raise ValueError(f"detrend_window_s must be > 0, got {cfg.detrend_window_s!r}")
            window_samples = max(1, int(round(win_s / step)))
            x, mask = _moving_mean_detrend(x, mask, window_samples)
        # mode == "none": keep deviation as-is

    n_valid = int(mask.sum())
    if n_valid:
        mean = float(x[mask].mean())
        std = float(x[mask].std(ddof=0))
    else:
        mean, std = float("nan"), float("nan")
    degenerate = (n_valid < 2) or (std <= _STD_FLOOR)

    standardize = bool(cfg.standardize)
    applied = standardize and n_valid >= 2 and std > _STD_FLOOR
    if applied:
        x = x / std

    values = np.where(mask, x, 0.0).astype(np.float64)
    info: dict[str, Any] = {
        "detrend": mode,
        "standardize": standardize,
        "mean": mean,
        "std": std,
        "n_valid": n_valid,
        "valid_fraction": (n_valid / n) if n else 0.0,
        "nominal_hz": nominal,
        "standardize_applied": applied,
    }
    if window_samples is not None:
        info["detrend_window_s"] = float(cfg.detrend_window_s)
        info["detrend_window_samples"] = window_samples
    return PreparedTrace(
        values=values, mask=mask, step_s=step, t0_utc=trace.t0_utc,
        t_first_s=t_first_s, n=n, degenerate=bool(degenerate), info=info,
    )
