"""Playback-rate (time-scale) estimate from the fundamental-equivalent trace.

Philosophy
==========
A playback-rate change by ``a`` scales **every** frequency by ``a`` and the
duration by 1/a.  The fundamental-equivalent trace therefore drifts from the
plausible grid band (Nepal: 49.9–50.05 Hz per grid code ⇒ ``a`` inside
[0.998, 1.001]).  A persistent offset beyond that band is a time-scale clue,
but the sensitivity is only ~0.1–0.4 %: small speed changes cannot be detected.

Harmonic ratios (f_k / k across harmonics) **cannot** detect a time-scale
change — a resample scales all harmonics by the same factor.  ``harmonic_ratio
_check`` therefore only catches estimator failures or genuine harmonic
distortion, not rate changes.

The output is an estimate and its sigma — never a decision.  The threshold
``EditConfig.time_scale_threshold`` (default 0.005) is PROVISIONAL.
"""
from __future__ import annotations

from typing import Optional

import numpy as np

_MAD_TO_SIGMA = 1.4826


def estimate_time_scale(
    freq0_hz: np.ndarray,
    valid: np.ndarray,
    sigma_hz: Optional[np.ndarray],
    *,
    nominal_hz: float = 50.0,
    multi_harmonic_raw: Optional[dict[int, np.ndarray]] = None,
) -> tuple[float, float]:
    """Robust time-scale estimate from the fundamental-equivalent trace.

    Parameters
    ----------
    freq0_hz : np.ndarray
        Fundamental-equivalent frequency (Hz) — one value per sample.
    valid : np.ndarray (bool)
        Validity mask.
    sigma_hz : np.ndarray or None
        Per-sample sigma (currently unused by the estimator; kept for future
        weighting and for API compatibility with the batch signature).
    nominal_hz : float
        Nominal grid frequency (Hz).  a_hat = median(f0)/nominal.
    multi_harmonic_raw : dict[int, np.ndarray] or None
        Optional raw harmonic arrays (for ``harmonic_ratio_check``; ignored
        here — see that function's docstring for why ratios can't detect a
        rate change).

    Returns
    -------
    a_hat : float
        Estimated multiplier a (a=1 means no speed change).
    sigma_a : float
        Robust standard error of a_hat (from MAD / sqrt(n_eff)); +inf when the
        valid trace is too short to estimate it.
    """
    f = np.asarray(freq0_hz, dtype=np.float64)
    v = np.asarray(valid, dtype=bool)
    if f.shape != v.shape or f.ndim != 1:
        raise ValueError("estimate_time_scale: freq0_hz and valid must be 1-D of equal length")
    vals = f[v & np.isfinite(f)]
    n = int(vals.size)
    if n < 30:
        # Too short for a reliable median/MAD; documented behaviour per spec.
        return 1.0, float("inf")

    med = float(np.median(vals))
    mad = float(np.median(np.abs(vals - med)))
    sigma_hz_robust = _MAD_TO_SIGMA * mad
    if sigma_hz_robust < 1e-9:
        sigma_hz_robust = 1e-9

    # Lag-1 autocorrelation of the valid series
    if n >= 2:
        x0 = vals[:-1]
        x1 = vals[1:]
        v0 = float(x0.var())
        v1 = float(x1.var())
        if v0 > 0.0 and v1 > 0.0:
            rho1 = float(np.corrcoef(x0, x1)[0, 1])
        else:
            rho1 = 0.0
    else:
        rho1 = 0.0
    rho1 = max(min(rho1, 0.99), -0.99)
    n_eff = max(1.0, n * (1.0 - rho1) / (1.0 + rho1))

    a_hat = med / float(nominal_hz)
    sigma_a = sigma_hz_robust / (float(nominal_hz) * float(np.sqrt(n_eff)))
    return float(a_hat), float(sigma_a)


def harmonic_ratio_check(
    multi_harmonic_raw: dict[int, np.ndarray],
) -> dict[int, float]:
    """Per-harmonic relative error of f_k/k vs the consensus value.

    A playback-rate change scales all harmonics by ``a``, so f_k/k shifts by
    ``a`` in the same way as f_0 — ratios alone CANNOT detect a rate change.
    This check only flags estimator failures or genuine harmonic distortion.

    Returns ``{k: |median(f_k)/k - consensus| / consensus}`` — empty dict if
    there are fewer than two usable harmonics.
    """
    if not multi_harmonic_raw:
        return {}
    per_k_med: dict[int, float] = {}
    for k, arr in multi_harmonic_raw.items():
        a = np.asarray(arr, dtype=np.float64)
        finite = a[np.isfinite(a) & (a > 0.0)]
        if finite.size == 0:
            continue
        per_k_med[int(k)] = float(np.median(finite / float(k)))
    if len(per_k_med) < 2:
        return {}
    ref = float(np.median(list(per_k_med.values())))
    return {k: abs(v - ref) / ref for k, v in per_k_med.items()}
