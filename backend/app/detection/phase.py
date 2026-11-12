"""Within-audio phase-continuity detection (never cross-sensor phase).

Philosophy
==========
Phase is only meaningful *within one audio trace*: different sensors start
with different absolute phases.  A **discontinuity** in the phase of the
narrowband analytic signal suggests a cut, splice or estimator failure;
natural grid behaviour never produces such a jump in a single continuous
recording.

The residual tested here is::

    e_i = wrap[ φ(t_i + Δt) − φ(t_i) − 2π f̂_i Δt ]

where ``f̂_i`` is the slope of a local linear phase fit over
``±fit_half_window_s`` that **excludes ±1 raw sample around t_i** so a jump at
t_i cannot hide in the fit.

What this cannot see
--------------------
An edit at an **exact integer multiple of the period** (e.g. a 10 ms cut for a
100 Hz harmonic) leaves the analytic phase continuous and yields a residual
near zero — this is a fundamental limitation of phase-based detection, and a
conservative CUSUM/jump detector is our main defence.

All randomness / seeds: none — deterministic.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np
from scipy.signal import hilbert

_MAD_TO_SIGMA = 1.4826


@dataclass
class PhaseProduct:
    """Narrow-band analytic-signal phase product (owned by B5-D for utility)."""

    t_s: np.ndarray  # sample times (s from audio start) at the narrow-band work rate
    phase_rad: np.ndarray  # unwrapped phase
    fs_hz: float
    harmonic: int
    centre_hz: float
    envelope: Optional[np.ndarray] = None  # |analytic|; optional but enables dropout masking


def phase_product(
    narrowband: np.ndarray,
    fs: float,
    harmonic: int,
    centre_hz: float,
) -> PhaseProduct:
    """Analytic-signal phase of the narrow-band harmonic.

    Parameters
    ----------
    narrowband : np.ndarray (float64)
        Band-passed narrow-band signal (length n) at the work rate.
    fs : float
        Sample rate (Hz) of the narrow-band signal.
    harmonic : int
        Harmonic number k (for bookkeeping).
    centre_hz : float
        Nominal centre frequency of the narrow band (Hz).

    Notes
    -----
    * Analytic signal via ``scipy.signal.hilbert``.
    * Phase is unwrapped.
    * No reference is used; do NOT compare to any other sensor's phase.
    """
    x = np.asarray(narrowband, dtype=np.float64)
    if x.ndim != 1:
        raise ValueError("narrowband must be 1-D")
    fs = float(fs)
    if fs <= 0:
        raise ValueError("fs must be > 0")
    n = x.shape[0]
    if n == 0:
        return PhaseProduct(
            t_s=np.array([], dtype=np.float64),
            phase_rad=np.array([], dtype=np.float64),
            fs_hz=fs, harmonic=int(harmonic), centre_hz=float(centre_hz),
            envelope=np.array([], dtype=np.float64),
        )
    analytic = hilbert(x)
    phase = np.unwrap(np.angle(analytic))
    envelope = np.abs(analytic)
    t_s = np.arange(n, dtype=np.float64) / fs
    return PhaseProduct(
        t_s=t_s,
        phase_rad=phase,
        fs_hz=fs,
        harmonic=int(harmonic),
        centre_hz=float(centre_hz),
        envelope=envelope,
    )


def _wrap_radians(x: np.ndarray) -> np.ndarray:
    return (x + np.pi) % (2.0 * np.pi) - np.pi


def phase_residual(
    pp: PhaseProduct,
    *,
    fit_half_window_s: float = 3.0,
    step_s: float = 1.0,
    exclude_half_samples: int = 1,
    envelope_frac: float = 0.1,
) -> tuple[np.ndarray, np.ndarray]:
    """Residual of the phase prediction on a `step_s` grid.

    Parameters
    ----------
    pp : PhaseProduct
    fit_half_window_s : float
        Half-width of the local linear fit around each evaluated instant.
    step_s : float
        Grid spacing of the returned residual series.
    exclude_half_samples : int
        Number of raw samples excluded from the fit on each side of the
        evaluated instant (default 1 — the +-1 sample from the spec).  This
        keeps a jump at the instant from corrupting the slope estimate.
    envelope_frac : float
        If ``pp.envelope`` is present, samples with envelope below
        ``envelope_frac * median(envelope)`` are treated as dropouts and their
        residuals are set to NaN.

    Returns
    -------
    times_s : np.ndarray
        Times (s from audio start) on a near-`step_s` grid.
    residual_z : np.ndarray
        Robust z-score of the wrapped residual (median-centred, MAD-scaled).
    """
    fs = float(pp.fs_hz)
    if fs <= 0 or step_s <= 0:
        raise ValueError("phase_residual: fs and step_s must be > 0")
    n = pp.t_s.shape[0]
    if n < 4:
        return np.array([], dtype=np.float64), np.array([], dtype=np.float64)

    step_samples = max(1, int(round(step_s * fs)))
    fit_half_samples = max(2, int(round(fit_half_window_s * fs)))

    if pp.envelope is not None and pp.envelope.shape[0] == n:
        med_env = float(np.median(pp.envelope))
        if med_env > 0:
            env_ok = pp.envelope > envelope_frac * med_env
        else:
            env_ok = np.ones(n, dtype=bool)
    else:
        env_ok = np.ones(n, dtype=bool)

    phase = np.asarray(pp.phase_rad, dtype=np.float64)
    finite_phase = np.isfinite(phase)

    eval_indices = np.arange(step_samples, n - step_samples + 1, step_samples)
    times_out: list[float] = []
    residuals_out: list[float] = []

    for i in eval_indices:
        j = i + step_samples
        if j >= n:
            break
        if not (finite_phase[i] and finite_phase[j] and env_ok[i] and env_ok[j]):
            continue

        lo = max(0, i - fit_half_samples)
        hi = min(n - 1, i + fit_half_samples)
        idx = np.arange(lo, hi + 1)
        keep = (idx < i - exclude_half_samples) | (idx > i + exclude_half_samples)
        idx_keep = idx[keep]
        if idx_keep.size < 4:
            continue
        p_fit = phase[idx_keep]
        if not np.all(np.isfinite(p_fit)):
            continue
        t_fit = pp.t_s[idx_keep]
        t_mean = float(t_fit.mean())
        # Least-squares linear fit: p = a + slope * (t - t_mean)
        A = np.column_stack([np.ones(idx_keep.size), t_fit - t_mean])
        try:
            coef, *_ = np.linalg.lstsq(A, p_fit, rcond=None)
        except np.linalg.LinAlgError:
            continue
        slope = float(coef[1])  # rad/s
        f_hat = slope / (2.0 * np.pi)  # Hz

        dt = (j - i) / fs
        e = float(_wrap_radians(phase[j] - phase[i] - 2.0 * np.pi * f_hat * dt))
        times_out.append(i / fs)
        residuals_out.append(e)

    times_s = np.asarray(times_out, dtype=np.float64)
    residuals = np.asarray(residuals_out, dtype=np.float64)
    if residuals.size == 0:
        return times_s, residuals
    med = float(np.median(residuals))
    mad = float(np.median(np.abs(residuals - med)))
    sigma = _MAD_TO_SIGMA * mad
    if sigma < 1e-9:
        sigma = 1e-9
    z = (residuals - med) / sigma
    return times_s, z
