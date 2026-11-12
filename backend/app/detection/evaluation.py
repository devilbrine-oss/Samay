"""Event-level and classification scoring for SAMAY (CONTRACT v1.0, B5-Q).

Pure scoring helpers: no DSP, no I/O, no global state. All times are **seconds**
(float64) on the audio timeline; a point event (a cut) has ``t_start_s == t_end_s``.

The matching tolerance is always an explicit argument and is always echoed back
in the result, because a precision/recall number without its tolerance is not
interpretable.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Sequence

import numpy as np

logger = logging.getLogger(__name__)

DEFAULT_TOLERANCE_S: float = 1.0


@dataclass
class TruthEvent:
    """A ground-truth edit interval in the OUTPUT audio timeline (seconds).

    ``type`` is free-form (e.g. "cut", "splice", "speed"); scoring is type-agnostic.
    Point events use ``t_start_s == t_end_s``.
    """
    t_start_s: float
    t_end_s: float
    type: str

    def __post_init__(self) -> None:
        self.t_start_s = float(self.t_start_s)
        self.t_end_s = float(self.t_end_s)
        if not (np.isfinite(self.t_start_s) and np.isfinite(self.t_end_s)):
            raise ValueError("TruthEvent times must be finite")
        if self.t_end_s < self.t_start_s:
            raise ValueError(
                f"TruthEvent t_end_s ({self.t_end_s}) < t_start_s ({self.t_start_s})"
            )
        if not isinstance(self.type, str) or not self.type:
            raise ValueError("TruthEvent.type must be a non-empty string")


def _validate_interval(start: float, end: float, what: str) -> tuple[float, float]:
    s, e = float(start), float(end)
    if not (np.isfinite(s) and np.isfinite(e)):
        raise ValueError(f"{what} interval must be finite, got ({start}, {end})")
    if e < s:
        raise ValueError(f"{what} interval end {e} precedes start {s}")
    return s, e


def match_events(
    pred: Sequence[tuple[float, float]],
    truth: Sequence[TruthEvent],
    tolerance_s: float = DEFAULT_TOLERANCE_S,
) -> dict:
    """One-to-one greedy matching of predicted intervals to truth events.

    A pair is admissible when the two intervals, **each extended by
    ``tolerance_s`` on both sides**, intersect:
    ``max(ps, ts) - tolerance_s <= min(pe, te) + tolerance_s``.
    Consequence (documented on purpose): two *point* events match when their
    distance is <= ``2 * tolerance_s``.

    Admissible pairs are consumed greedily, best first, by
    ``(separation of the raw intervals, |centre distance|, pred_idx, truth_idx)``
    so the result is deterministic. Each truth event and each prediction is used
    at most once; a duplicate detection of the same truth event therefore counts
    as one false positive.

    Args:
        pred: predicted intervals ``(t_start_s, t_end_s)`` in seconds.
        truth: ground-truth events.
        tolerance_s: >= 0, finite; echoed in the result.

    Returns:
        dict with "tp", "fp", "fn", "matches" (list of ``(pred_idx, truth_idx)``
        sorted by prediction index), "unmatched_pred", "missed_truth",
        "tolerance_s", "n_pred", "n_truth".

    Raises:
        ValueError: negative/non-finite tolerance or malformed intervals.

    Complexity: O(P*T log(P*T)) in the number of events (never per sample).
    """
    tol = float(tolerance_s)
    if not np.isfinite(tol) or tol < 0.0:
        raise ValueError(f"tolerance_s must be finite and >= 0, got {tolerance_s!r}")

    preds = [_validate_interval(s, e, f"pred[{i}]") for i, (s, e) in enumerate(pred)]
    truths = [
        _validate_interval(t.t_start_s, t.t_end_s, f"truth[{i}]") for i, t in enumerate(truth)
    ]

    candidates: list[tuple[float, float, int, int]] = []
    for pi, (ps, pe) in enumerate(preds):
        for ti, (ts, te) in enumerate(truths):
            if max(ps, ts) - tol > min(pe, te) + tol:
                continue  # extended intervals do not intersect
            separation = max(0.0, max(ps, ts) - min(pe, te))
            centre_distance = abs(0.5 * (ps + pe) - 0.5 * (ts + te))
            candidates.append((separation, centre_distance, pi, ti))
    candidates.sort()

    used_pred: set[int] = set()
    used_truth: set[int] = set()
    matches: list[tuple[int, int]] = []
    for _sep, _dist, pi, ti in candidates:
        if pi in used_pred or ti in used_truth:
            continue
        used_pred.add(pi)
        used_truth.add(ti)
        matches.append((pi, ti))
    matches.sort()

    unmatched_pred = [i for i in range(len(preds)) if i not in used_pred]
    missed_truth = [i for i in range(len(truths)) if i not in used_truth]
    return {
        "tp": len(matches),
        "fp": len(unmatched_pred),
        "fn": len(missed_truth),
        "matches": matches,
        "unmatched_pred": unmatched_pred,
        "missed_truth": missed_truth,
        "tolerance_s": tol,
        "n_pred": len(preds),
        "n_truth": len(truths),
    }


def event_scores(tp: int, fp: int, fn: int) -> dict:
    """Precision / recall / F1 with explicit denominators (0.0 when undefined).

    Args:
        tp, fp, fn: non-negative integer counts.

    Returns:
        dict with "precision", "recall", "f1", the counts, "n_pred", "n_truth",
        "precision_denominator" (tp+fp) and "recall_denominator" (tp+fn).

    Raises:
        ValueError: negative or non-integer counts.
    """
    counts = []
    for name, value in (("tp", tp), ("fp", fp), ("fn", fn)):
        if isinstance(value, bool) or not isinstance(value, (int, np.integer)) or value < 0:
            raise ValueError(f"{name} must be a non-negative integer, got {value!r}")
        counts.append(int(value))
    tp_i, fp_i, fn_i = counts
    n_pred, n_truth = tp_i + fp_i, tp_i + fn_i
    precision = tp_i / n_pred if n_pred else 0.0
    recall = tp_i / n_truth if n_truth else 0.0
    f1 = (2.0 * precision * recall / (precision + recall)) if (precision + recall) > 0.0 else 0.0
    return {
        "precision": float(precision),
        "recall": float(recall),
        "f1": float(f1),
        "tp": tp_i,
        "fp": fp_i,
        "fn": fn_i,
        "n_pred": n_pred,
        "n_truth": n_truth,
        "precision_denominator": n_pred,
        "recall_denominator": n_truth,
    }


def false_alarms_per_minute(n_false: int, total_duration_s: float) -> float:
    """False alarms per minute of observed audio.

    Args:
        n_false: number of false positives (>= 0).
        total_duration_s: total observed duration in seconds.

    Returns:
        ``n_false / (total_duration_s / 60)``; **0.0 when total_duration_s <= 0**
        (no observation time => no measurable rate, never infinity).

    Raises:
        ValueError: negative/non-integer count or non-finite/negative duration.
    """
    if isinstance(n_false, bool) or not isinstance(n_false, (int, np.integer)) or n_false < 0:
        raise ValueError(f"n_false must be a non-negative integer, got {n_false!r}")
    duration = float(total_duration_s)
    if not np.isfinite(duration) or duration < 0.0:
        raise ValueError(f"total_duration_s must be finite and >= 0, got {total_duration_s!r}")
    if duration == 0.0:
        return 0.0
    return float(int(n_false) / (duration / 60.0))


def macro_f1(y_true: Sequence[str], y_pred: Sequence[str], labels: Sequence[str]) -> dict:
    """Per-class precision/recall/F1, unweighted macro-F1 and a confusion matrix.

    Args:
        y_true, y_pred: equal-length label sequences.
        labels: the closed label vocabulary (non-empty, unique). Every entry of
            y_true/y_pred must be in it.

    Returns:
        dict with "labels", "per_class" (label -> tp/fp/fn/support/precision/
        recall/f1 + denominators), "macro_f1" (unweighted mean over **all**
        labels, including classes with zero support, whose F1 is 0.0),
        "confusion_matrix" (nested dict ``[true][pred] -> count``, full matrix),
        "n" and "accuracy".

    Raises:
        ValueError: length mismatch, empty/duplicate labels, or unknown label.
    """
    labels = list(labels)
    if not labels:
        raise ValueError("labels must be a non-empty vocabulary")
    if len(set(labels)) != len(labels):
        raise ValueError("labels must be unique")
    if len(y_true) != len(y_pred):
        raise ValueError(f"length mismatch: y_true={len(y_true)} y_pred={len(y_pred)}")
    known = set(labels)
    for name, seq in (("y_true", y_true), ("y_pred", y_pred)):
        unknown = sorted({v for v in seq if v not in known})
        if unknown:
            raise ValueError(f"{name} contains labels outside the vocabulary: {unknown}")

    confusion = {t: {p: 0 for p in labels} for t in labels}
    for t, p in zip(y_true, y_pred):
        confusion[t][p] += 1

    per_class: dict[str, dict] = {}
    for label in labels:
        tp = confusion[label][label]
        fp = sum(confusion[t][label] for t in labels if t != label)
        fn = sum(confusion[label][p] for p in labels if p != label)
        scores = event_scores(tp, fp, fn)
        scores["support"] = sum(confusion[label].values())
        per_class[label] = scores

    n = len(y_true)
    correct = sum(confusion[label][label] for label in labels)
    return {
        "labels": labels,
        "per_class": per_class,
        "macro_f1": float(np.mean([per_class[label]["f1"] for label in labels])),
        "confusion_matrix": confusion,
        "n": n,
        "accuracy": float(correct / n) if n else 0.0,
    }
