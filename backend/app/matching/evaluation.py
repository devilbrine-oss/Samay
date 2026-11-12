"""SAMAY evaluation bookkeeping (CONTRACT v1.0, batch B4-Q).

Pure statistics helpers: Wilson score intervals and per-group trial
summaries. Every rate is reported WITH its denominator and Wilson CI;
undefined rates (empty denominator) are None, never a bare 0%.
"""
from __future__ import annotations

from dataclasses import dataclass, fields
from typing import Literal

import numpy as np

__all__ = ["TrialOutcome", "wilson_interval", "summarise_trials"]


@dataclass
class TrialOutcome:
    kind: Literal["positive", "negative"]
    true_lag_s: float | None
    found_lag_s: float | None
    rank1_correct: bool | None   # positives only: top candidate within tolerance of truth
    accepted: bool               # p <= alpha AND not ambiguous AND rho >= min_correlation
    p_value: float | None
    duration_s: float
    tags: dict[str, str]


def wilson_interval(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    """Wilson score interval for k successes in n trials. n == 0 => (0.0, 1.0).

    Validates 0 <= k <= n and z > 0 (ValueError otherwise). Result clamped to
    [0, 1]. Default z = 1.959964 (~95%).
    """
    if not isinstance(n, (int, np.integer)) or n < 0:
        raise ValueError(f"n must be an int >= 0, got {n!r}")
    if not isinstance(k, (int, np.integer)) or not (0 <= k <= n):
        raise ValueError(f"k must be an int in 0..n (n={n}), got {k!r}")
    z = float(z)
    if not np.isfinite(z) or z <= 0:
        raise ValueError(f"z must be > 0, got {z!r}")
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    z2 = z * z
    denom = 1.0 + z2 / n
    centre = (p + z2 / (2.0 * n)) / denom
    half = (z * np.sqrt(p * (1.0 - p) / n + z2 / (4.0 * n * n))) / denom
    return (float(max(0.0, centre - half)), float(min(1.0, centre + half)))


def _rate_block(num: int, den: int, extra: dict) -> dict:
    lo, hi = wilson_interval(num, den)
    return {**extra, "k": int(num), "n": int(den),
            "rate": (num / den) if den else None,
            "wilson_lo": lo, "wilson_hi": hi}


_OUTCOME_FIELDS = {f.name for f in fields(TrialOutcome)}


def _group_value(o: TrialOutcome, key: str):
    if key in _OUTCOME_FIELDS:
        return getattr(o, key)
    return o.tags.get(key, "<missing>")


def _sort_key(key: tuple) -> tuple:
    out = []
    for v in key:
        if isinstance(v, bool):
            out.append((2, str(v)))
        elif isinstance(v, (int, float)):
            out.append((0, float(v)))
        elif v is None:
            out.append((1, ""))
        else:
            out.append((2, str(v)))
    return tuple(out)


def summarise_trials(
    outcomes: list[TrialOutcome],
    *,
    lag_tolerance_s: float,
    group_by: tuple[str, ...] = ("duration_s",),
) -> list[dict]:
    """Per-group bookkeeping. ALWAYS includes denominators.

    Bookkeeping (documented conventions):
    * Positives: correctness = rank1_correct if not None, else derived from
      |found_lag_s - true_lag_s| <= lag_tolerance_s when both are present.
      TP = accepted AND correct; FN = every other determinable positive
      (rejected, or accepted at a wrong lag); inconclusive = accepted but
      correctness undeterminable (excluded from FRR and rank1 denominators).
    * rank1: k = positives with correct == True (acceptance-independent);
      n = positives with determinable correctness.
    * Negatives: FP = accepted; TN = not accepted. FAR = FP/(FP+TN).
    * FRR = FN/(FN+TP). Empty denominators => rate None, Wilson (0, 1).

    group_by keys resolve to TrialOutcome fields first, then tags (missing
    tag -> "<missing>"). Groups are returned in deterministic order (numeric
    keys ascending). Each dict: group, n_pos, n_neg, rank1{k,n,rate,CI},
    far{fp,tn,k,n,rate,CI}, frr{fn,tp,k,n,rate,CI}, inconclusive,
    lag_tolerance_s. Empty input => [].
    """
    tol = float(lag_tolerance_s)
    if not np.isfinite(tol) or tol < 0:
        raise ValueError(f"lag_tolerance_s must be >= 0, got {lag_tolerance_s!r}")

    groups: dict[tuple, dict] = {}
    for o in outcomes:
        if o.kind not in ("positive", "negative"):
            raise ValueError(f"unknown TrialOutcome.kind {o.kind!r}")
        key = tuple(_group_value(o, k) for k in group_by)
        g = groups.get(key)
        if g is None:
            g = {"n_pos": 0, "n_neg": 0, "rank1_k": 0, "rank1_n": 0,
                 "tp": 0, "fn": 0, "fp": 0, "tn": 0, "inconclusive": 0}
            groups[key] = g
        if o.kind == "negative":
            g["n_neg"] += 1
            g["fp" if o.accepted else "tn"] += 1
            continue
        g["n_pos"] += 1
        correct = o.rank1_correct
        if correct is None and o.found_lag_s is not None and o.true_lag_s is not None:
            correct = abs(float(o.found_lag_s) - float(o.true_lag_s)) <= tol
        if correct is not None:
            g["rank1_n"] += 1
            if correct:
                g["rank1_k"] += 1
        if o.accepted and correct is None:
            g["inconclusive"] += 1
        elif o.accepted and correct:
            g["tp"] += 1
        else:
            g["fn"] += 1

    result: list[dict] = []
    for key in sorted(groups, key=_sort_key):
        g = groups[key]
        result.append({
            "group": dict(zip(group_by, key)),
            "n_pos": g["n_pos"],
            "n_neg": g["n_neg"],
            "rank1": _rate_block(g["rank1_k"], g["rank1_n"], {}),
            "far": _rate_block(g["fp"], g["fp"] + g["tn"], {"fp": g["fp"], "tn": g["tn"]}),
            "frr": _rate_block(g["fn"], g["fn"] + g["tp"], {"fn": g["fn"], "tp": g["tp"]}),
            "inconclusive": g["inconclusive"],
            "lag_tolerance_s": tol,
        })
    return result
