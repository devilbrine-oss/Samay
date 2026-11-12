"""Suspicious frequency-jump detection via robust standardised first differences.

Philosophy (module docstring)
=============================
Edit detection is a **separate question** from timestamp matching.  Output is
a list of suspicious intervals for expert review, **never** "this was edited".
Natural grid disturbances (load shedding, generator trips), recording
dropouts, and estimator failures can mimic edits.  Edits that preserve
continuity (aligned cuts, crossfades, cuts at exact integer multiples of the
10 ms / 20 ms period) may be invisible.

Baseline (mu_d, sigma_d) is estimated **from the trace itself** using a robust
estimator (median + 1.4826·MAD).  A small number of injected jumps therefore
does NOT inflate the threshold — the statistics stay dominated by the
ordinary grid noise.

Gaps: a gap in the valid mask is NOT an edit.  The first difference across the
gap is undefined and set to NaN; it is **never** bridged.  Gaps are reported
separately by ``event_detection.py`` (``gaps_s``).
"""
from __future__ import annotations

import numpy as np

_MAD_TO_SIGMA = 1.4826


def first_difference(
    freq_hz: np.ndarray, valid: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Per-sample first differences on a monotone grid.

    Parameters
    ----------
    freq_hz : np.ndarray (float64)
        Frequency trace (same length as `valid`).
    valid : np.ndarray (bool)
        Validity mask.  `valid[i] == True` implies `freq_hz[i]` is finite.

    Returns
    -------
    d : np.ndarray (float64)
        ``d[0] == NaN``; for i ≥ 1, ``d[i] = freq_hz[i] - freq_hz[i-1]`` if
        BOTH neighbours are valid and finite; otherwise NaN.
    d_valid : np.ndarray (bool)
        Same shape; True only where both neighbours were valid and finite.
        ``d_valid[0] == False``.
    """
    f = np.asarray(freq_hz, dtype=np.float64)
    v = np.asarray(valid, dtype=bool)
    if f.ndim != 1 or v.ndim != 1 or f.shape != v.shape:
        raise ValueError("first_difference: freq_hz and valid must be 1-D of equal length")
    n = f.shape[0]
    d = np.full(n, np.nan, dtype=np.float64)
    dv = np.zeros(n, dtype=bool)
    if n < 2:
        return d, dv
    finite = np.isfinite(f)
    same = v[1:] & v[:-1] & finite[1:] & finite[:-1]
    d[1:] = np.where(same, np.diff(f), np.nan)
    dv[1:] = same
    return d, dv


def robust_baseline(
    d: np.ndarray, d_valid: np.ndarray, mode: str = "robust"
) -> tuple[float, float]:
    """Baseline (mu_d, sigma_d) of the first differences.

    ``mode="robust"`` (default): median and 1.4826·MAD — resistant to a small
    fraction of injected edits.
    ``mode="gaussian"``: mean and std(ddof=1) — for comparison / diagnostics.

    sigma is floored at 1e-6 Hz to avoid division by zero.
    """
    dd = np.asarray(d, dtype=np.float64)
    dv = np.asarray(d_valid, dtype=bool)
    if dd.shape != dv.shape:
        raise ValueError("robust_baseline: d and d_valid must have the same shape")
    vals = dd[dv & np.isfinite(dd)]
    if vals.size == 0:
        return 0.0, 1e-6
    if mode == "robust":
        mu = float(np.median(vals))
        mad = float(np.median(np.abs(vals - mu)))
        sigma = _MAD_TO_SIGMA * mad
    elif mode == "gaussian":
        mu = float(np.mean(vals))
        sigma = float(np.std(vals, ddof=1)) if vals.size > 1 else 1e-6
    else:
        raise ValueError(f"robust_baseline: mode must be 'robust' or 'gaussian', got {mode!r}")
    return mu, max(sigma, 1e-6)


def standardized_residual(
    d: np.ndarray, d_valid: np.ndarray, mu_d: float, sigma_d: float
) -> np.ndarray:
    """r_i = (d_i - mu_d)/sigma_d, NaN where d is invalid or not finite."""
    dd = np.asarray(d, dtype=np.float64)
    dv = np.asarray(d_valid, dtype=bool)
    r = np.full(dd.shape, np.nan, dtype=np.float64)
    m = dv & np.isfinite(dd)
    r[m] = (dd[m] - float(mu_d)) / float(sigma_d)
    return r


def jump_candidates(r: np.ndarray, z_threshold: float) -> np.ndarray:
    """Indices where ``|r_i| >= z_threshold``, one per contiguous run.

    Runs of adjacent hits are collapsed to a single index — the one with
    maximum |r| in that run.
    """
    rr = np.asarray(r, dtype=np.float64)
    thr = float(z_threshold)
    finite = np.isfinite(rr)
    hits = finite & (np.abs(rr) >= thr)
    idx = np.flatnonzero(hits)
    if idx.size == 0:
        return np.array([], dtype=np.int64)
    # Split into groups of consecutive indices
    breaks = np.where(np.diff(idx) > 1)[0] + 1
    groups = np.split(idx, breaks)
    out = [int(g[np.argmax(np.abs(rr[g]))]) for g in groups]
    return np.asarray(sorted(out), dtype=np.int64)
