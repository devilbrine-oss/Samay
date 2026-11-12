"""Empirical p-value machinery (CONTRACT v1.0).

The observed score is the *maximum* of ρ over all tested lags.  Under the null
hypothesis the maximum over the same number of lags also has a much heavier
tail than a single-lag ρ — so we must compare the observed maximum against the
distribution of *maximum-over-the-same-search* scores computed from surrogate
traces (00_CONTEXT §2 rule 3).
"""
from __future__ import annotations

from typing import Optional

import numpy as np

from app.matching.correlation import masked_ncc
from app.matching.null_models import NullSurrogates
from app.matching.trace_prepare import PreparedTrace
from app.physics.config import MatchConfig


def empirical_p_value(s_obs: float, null_scores: np.ndarray) -> float:
    """Empirical p-value `(1 + #{S_j >= S_obs}) / (M + 1)`.

    NaN entries in `null_scores` are dropped before counting M.  Raises
    ``ValueError`` if no finite null scores are supplied (M == 0 → p is
    undefined; callers must record ``NULL_UNAVAILABLE``).
    """
    arr = np.asarray(null_scores, dtype=np.float64)
    finite = arr[np.isfinite(arr)]
    M = int(finite.size)
    if M == 0:
        raise ValueError("empirical_p_value: null_scores contains no finite entries (M == 0)")
    count = int(np.sum(finite >= float(s_obs)))
    return (1.0 + count) / (M + 1.0)


def min_achievable_p(m: int) -> float:
    """Smallest non-zero p-value obtainable with M null replicates: 1 / (M + 1)."""
    if m < 0:
        raise ValueError("m must be >= 0")
    return 1.0 / (m + 1.0)


def null_max_scores(
    audio: PreparedTrace,
    reference: PreparedTrace,
    surrogates: NullSurrogates,
    lag_range: tuple[int, int],
    cfg: MatchConfig,
) -> np.ndarray:
    """For each surrogate run the SAME full search and take max ρ.

    Rationale: the observed score is a maximum over |lag_range| lags; the null
    must be a maximum over the same number of lags to preserve the
    extreme-value structure (see module docstring).

    Replicates whose search yields no valid lag (all NaN) get score ``-1.0`` —
    the lowest possible ρ — so they cannot inflate the p-value.
    """
    if audio is None or reference is None:
        raise ValueError("null_max_scores requires prepared traces")
    if surrogates is None:
        raise ValueError("null_max_scores requires surrogates")

    min_overlap = int(np.ceil(cfg.min_overlap_s / float(audio.step_s)))
    scores = np.empty(len(surrogates.values), dtype=np.float64)
    for j, (vals, mask) in enumerate(zip(surrogates.values, surrogates.masks)):
        ncc = masked_ncc(
            vals,
            mask,
            reference.values,
            reference.mask,
            min_overlap=min_overlap,
            min_valid_fraction=float(cfg.min_valid_fraction),
            lag_range=lag_range,
        )
        if ncc.rho.size == 0 or np.all(np.isnan(ncc.rho)):
            scores[j] = -1.0
        else:
            scores[j] = float(np.nanmax(ncc.rho))
    return scores


def significance_summary(s_obs: float, null_scores: np.ndarray, alpha: float) -> dict:
    """Compact summary used by tests and callers that want a quick view.

    Keys: ``p``, ``M``, ``p_min``, ``resolution_ok``, ``quantiles``
    (``{50, 95, 99}`` of the finite null scores).
    """
    arr = np.asarray(null_scores, dtype=np.float64)
    finite = arr[np.isfinite(arr)]
    M = int(finite.size)
    if M == 0:
        return {"p": None, "M": 0, "p_min": None, "resolution_ok": False, "quantiles": {}}
    p = empirical_p_value(s_obs, finite)
    p_min = min_achievable_p(M)
    quantiles = {
        50: float(np.percentile(finite, 50)),
        95: float(np.percentile(finite, 95)),
        99: float(np.percentile(finite, 99)),
    }
    return {
        "p": p,
        "M": M,
        "p_min": p_min,
        "resolution_ok": p_min <= float(alpha),
        "quantiles": quantiles,
    }
