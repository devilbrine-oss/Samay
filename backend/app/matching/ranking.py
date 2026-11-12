"""SAMAY candidate ranking (CONTRACT v1.0, batch B4-Q).

Pure numpy, no I/O. Selects distinct local-maximum peaks of a correlation
curve with an exclusion zone, strongest first, deterministic under ties.
"""
from __future__ import annotations

import numpy as np

__all__ = ["find_distinct_peaks"]


def find_distinct_peaks(
    lags: np.ndarray, rho: np.ndarray, n: int, exclusion_samples: int
) -> list[tuple[int, float]]:
    """Return up to ``n`` (lag, rho) pairs, strongest first.

    Rules:
    * NaN rho values are ignored (treated as absent neighbours, not barriers).
    * A peak is a local maximum (>= both neighbours); equal-value plateaus are
      resolved to the LOWEST lag of the plateau. Missing neighbours (array
      ends) count as -inf, so endpoints and all-constant curves can peak.
    * After choosing a peak, every lag within ``exclusion_samples`` (inclusive)
      of it is suppressed.
    * Ties in rho are broken by lowest lag. n > available peaks returns all.
      n == 0, empty input, or all-NaN rho returns [].

    lags must be strictly ascending integers; rho same shape. Peak detection
    is vectorised over equal-value runs; selection is O(n * n_peaks).
    """
    lags = np.asarray(lags)
    rho = np.asarray(rho, dtype=np.float64)
    if lags.ndim != 1 or rho.ndim != 1 or lags.shape != rho.shape:
        raise ValueError("lags and rho must be 1-D arrays of equal length")
    if not isinstance(n, (int, np.integer)) or n < 0:
        raise ValueError(f"n must be an int >= 0, got {n!r}")
    if not isinstance(exclusion_samples, (int, np.integer)) or exclusion_samples < 0:
        raise ValueError(f"exclusion_samples must be an int >= 0, got {exclusion_samples!r}")
    L = lags.size
    if n == 0 or L == 0:
        return []
    if not (np.issubdtype(lags.dtype, np.integer)
            or np.all(np.isfinite(lags) & (lags == np.floor(lags)))):
        raise ValueError("lags must be integers")
    lags = lags.astype(np.int64)
    if L > 1 and np.any(np.diff(lags) <= 0):
        raise ValueError("lags must be strictly ascending")

    notnan = ~np.isnan(rho)
    if not notnan.any():
        return []
    r = np.where(notnan, rho, -np.inf)

    # Maximal runs of equal values -> one candidate per run (its lowest lag).
    change = np.flatnonzero(r[1:] != r[:-1]) + 1
    starts = np.concatenate(([0], change))
    ends = np.concatenate((change, [L])) - 1
    v = r[starts]
    left_out = np.where(starts > 0, r[np.maximum(starts - 1, 0)], -np.inf)
    right_out = np.where(ends < L - 1, r[np.minimum(ends + 1, L - 1)], -np.inf)
    is_peak = notnan[starts] & (v > left_out) & (v > right_out)
    p_idx = starts[is_peak]
    if p_idx.size == 0:
        return []
    p_lags = lags[p_idx]
    p_rho = rho[p_idx]

    order = np.lexsort((p_lags, -p_rho))  # strongest first, ties -> lowest lag
    chosen: list[tuple[int, float]] = []
    for j in order:
        lag = int(p_lags[j])
        if all(abs(lag - c[0]) > exclusion_samples for c in chosen):
            chosen.append((lag, float(p_rho[j])))
            if len(chosen) >= n:
                break
    return chosen
