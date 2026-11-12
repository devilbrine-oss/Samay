"""Timestamp-uncertainty budget (CONTRACT v1.0, rule 6).

Returns an *uncertainty budget estimate*, never a confidence interval.  Every
component is stored so downstream reports can decompose it.  Components are
combined in quadrature on the explicit assumption of independence — the caller
is told this in ``notes``.
"""
from __future__ import annotations

import math
from typing import Optional

import numpy as np


def timestamp_uncertainty_ms(
    lags_s: np.ndarray,
    rho: np.ndarray,
    best_idx: int,
    *,
    step_s: float,
    reference_clock_uncertainty_ms: Optional[float],
    audio_start_uncertainty_ms: Optional[float],
    window_s: Optional[float],
    rho_drop: float = 0.05,
    calibrated: bool = False,
) -> dict:
    """Build the timestamp uncertainty budget around the best lag.

    Parameters
    ----------
    lags_s, rho : 1-D arrays
        Lag grid in seconds and the corresponding ρ curve (NaN allowed).
    best_idx : int
        Index of the best (rank-1) lag in `lags_s`/`rho`.
    step_s : float
        Nominal lag spacing in seconds (used for the grid-resolution term).
    reference_clock_uncertainty_ms : float or None
        Reference timebase uncertainty (from `reference.meta["time_mapping"]
        ["uncertainty_ms"]` if available).
    audio_start_uncertainty_ms : float or None
        Audio recording start-time uncertainty.
    window_s : float or None
        STFT window length in seconds (contributes a uniform-window term).
    rho_drop : float
        Half-width of the peak is the contiguous run where
        ρ ≥ ρ_best − `rho_drop`.
    calibrated : bool
        Only `True` after a validation study; otherwise status is
        ``"uncalibrated"``.

    Returns
    -------
    dict with keys ``total_ms``, ``components_ms``, ``status``, ``notes``.
    """
    if step_s <= 0:
        raise ValueError("step_s must be > 0")
    lags_s = np.asarray(lags_s, dtype=np.float64)
    rho = np.asarray(rho, dtype=np.float64)
    if lags_s.shape != rho.shape:
        raise ValueError("lags_s and rho must have the same shape")
    n = int(lags_s.shape[0])
    if n == 0 or not (0 <= int(best_idx) < n):
        raise ValueError("best_idx out of range for lags_s/rho")

    notes: list[str] = []
    components: dict[str, float] = {}

    # 1) Grid resolution: ±step/2 uniform → std = step/(2·√3)
    grid_ms = float(step_s) * 1000.0 / math.sqrt(12.0)
    components["grid_resolution_ms"] = grid_ms

    # 2) Peak half-width: contiguous run around best where ρ ≥ ρ_best − rho_drop
    rho_best = float(rho[int(best_idx)])
    if math.isfinite(rho_best):
        threshold = rho_best - float(rho_drop)
        left = int(best_idx)
        while left > 0 and np.isfinite(rho[left - 1]) and rho[left - 1] >= threshold:
            left -= 1
        right = int(best_idx)
        while right < n - 1 and np.isfinite(rho[right + 1]) and rho[right + 1] >= threshold:
            right += 1
        half_width_samples = (right - left) / 2.0
        components["peak_halfwidth_ms"] = float(half_width_samples * step_s * 1000.0)
    else:
        notes.append("peak half-width not computed: ρ at best lag is NaN")

    # 3) Reference clock
    if reference_clock_uncertainty_ms is not None and math.isfinite(
        float(reference_clock_uncertainty_ms)
    ):
        components["reference_clock_ms"] = float(reference_clock_uncertainty_ms)
    else:
        components["reference_clock_ms"] = 0.0
        notes.append(
            "reference clock uncertainty unknown: budget is incomplete "
            "(treated as 0 in the total; do NOT report as a confidence interval)"
        )

    # 4) Audio clock
    if audio_start_uncertainty_ms is not None and math.isfinite(
        float(audio_start_uncertainty_ms)
    ):
        components["audio_clock_ms"] = float(audio_start_uncertainty_ms)
    else:
        components["audio_clock_ms"] = 0.0
        notes.append(
            "audio start uncertainty unknown: budget is incomplete "
            "(treated as 0 in the total)"
        )

    # 5) Analysis window (uniform within window/2 → std = window/(2·√3))
    if window_s is not None and math.isfinite(float(window_s)) and float(window_s) > 0:
        components["analysis_window_ms"] = float(window_s) * 1000.0 / (2.0 * math.sqrt(3.0))

    # Root-sum-square (explicit independence assumption)
    total = float(
        math.sqrt(sum(v * v for v in components.values() if v is not None and math.isfinite(v)))
    )
    notes.append("components combined in quadrature under independence assumption")
    notes.append(
        "total_ms is an uncertainty budget estimate, not a confidence interval"
    )
    status = "calibrated" if calibrated else "uncalibrated"
    return {
        "total_ms": total,
        "components_ms": components,
        "status": status,
        "notes": notes,
    }
