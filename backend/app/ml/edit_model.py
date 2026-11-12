"""Model B — advisory candidate-event class (B8).

Classes: unmodified / cut / insert_or_splice / speed_change, plus an explicit
``uncertain`` OUTPUT when max(prob) < confidence_threshold (chosen on validation
groups). ``uncertain`` is never a training target.

Refuses to train when any class is supported by fewer than 20 distinct groups:
a class learned from a handful of sessions is a memorised session, not a class.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from typing import Any, Optional, Sequence

import numpy as np
import sklearn
from sklearn.base import clone
from sklearn.calibration import CalibratedClassifierCV
from sklearn.metrics import f1_score
from sklearn.model_selection import GroupKFold

from app.detection.evaluation import TruthEvent, event_scores, false_alarms_per_minute, match_events
from app.ml.dataset import split_group_labels
from app.ml.features import FEATURE_NAMES_EDIT, to_matrix
from app.ml.model_card import build_model_card, proportion
from app.ml.quality_model import (
    TrainedModel,
    _classification_block,
    _proba_frame,
    _version,
    candidate_pipelines,
)

logger = logging.getLogger(__name__)

EDIT_TRAIN_CLASSES: list[str] = ["unmodified", "cut", "insert_or_splice", "speed_change"]
UNCERTAIN: str = "uncertain"
EDIT_OUTPUT_CLASSES: list[str] = EDIT_TRAIN_CLASSES + [UNCERTAIN]
MIN_GROUPS_PER_CLASS: int = 20
DEFAULT_EVENT_TOLERANCE_S: float = 1.0


def class_group_counts(y: Sequence[str], groups: Sequence[str]) -> dict[str, int]:
    """Number of DISTINCT groups supporting each class."""
    buckets: dict[str, set] = defaultdict(set)
    for label, group in zip(y, groups):
        buckets[str(label)].add(str(group))
    return {label: len(buckets.get(label, set())) for label in EDIT_TRAIN_CLASSES}


def _apply_confidence(proba: np.ndarray, classes: Sequence[str], threshold: float) -> np.ndarray:
    labels = np.asarray(classes, dtype=object)
    best = np.argmax(proba, axis=1)
    out = labels[best]
    out = np.where(proba.max(axis=1) < threshold, UNCERTAIN, out)
    return out


def train_edit_model(
    X: Any,
    y: Sequence[str],
    groups: Sequence[str],
    *,
    seed: int = 42,
    feature_names: Optional[Sequence[str]] = None,
    data_kinds: Sequence[str] = ("unknown",),
    cv_splits: int = 5,
    include_hist: bool = True,
    test_fraction: float = 0.25,
    val_fraction: float = 0.15,
    tolerance_s: float = DEFAULT_EVENT_TOLERANCE_S,
    min_groups_per_class: int = MIN_GROUPS_PER_CLASS,
) -> TrainedModel:
    """Train Model B under the same grouped discipline as Model A.

    Args:
        X, y, groups: candidate-event features, truth labels and session ids.
        tolerance_s: event-matching tolerance in seconds, declared up front and
            echoed in the metrics (event-level scoring uses the same value).
        min_groups_per_class: refusal threshold (default 20 distinct groups).

    Raises:
        ValueError: any class supported by fewer than ``min_groups_per_class``
            groups, bad labels/shapes, or too few groups to split.
    """
    names = list(feature_names) if feature_names is not None else list(FEATURE_NAMES_EDIT)
    matrix = to_matrix(X, names) if not isinstance(X, np.ndarray) else np.asarray(X, dtype=np.float64)
    labels = np.asarray(list(y), dtype=object)
    group_labels = np.asarray([str(g) for g in groups], dtype=object)
    if matrix.shape[0] != labels.size or labels.size != group_labels.size:
        raise ValueError(f"length mismatch: X={matrix.shape[0]}, y={labels.size}, groups={group_labels.size}")
    unknown = sorted(set(labels.tolist()) - set(EDIT_TRAIN_CLASSES))
    if unknown:
        raise ValueError(f"labels outside {EDIT_TRAIN_CLASSES}: {unknown} ('uncertain' is an output, not a target)")
    if not np.isfinite(tolerance_s) or tolerance_s < 0:
        raise ValueError(f"tolerance_s must be finite and >= 0, got {tolerance_s!r}")

    counts = class_group_counts(labels.tolist(), group_labels.tolist())
    tiny = {k: v for k, v in counts.items() if v < int(min_groups_per_class)}
    if tiny:
        raise ValueError(
            "refusing to train the edit model: classes supported by too few groups "
            f"{tiny} (need >= {min_groups_per_class} distinct groups per class; "
            f"present classes: {sorted(set(labels.tolist()))}). "
            "Collect more sessions — do not train on tiny classes."
        )

    idx = split_group_labels(group_labels.tolist(), test_fraction=test_fraction,
                             val_fraction=val_fraction, seed=seed)
    train, val, test = idx["train"], idx["val"], idx["test"]
    n_train_groups = len(set(group_labels[train].tolist()))
    folds = max(2, min(int(cv_splits), n_train_groups))

    scores: dict[str, dict] = {}
    for name, pipeline in candidate_pipelines(seed, include_hist=include_hist).items():
        oof = np.zeros((train.size, len(EDIT_TRAIN_CLASSES)), dtype=np.float64)
        for fit_idx, hold_idx in GroupKFold(n_splits=folds).split(matrix[train], labels[train], group_labels[train]):
            model = clone(pipeline)
            model.fit(matrix[train][fit_idx], labels[train][fit_idx])
            oof[hold_idx] = _proba_frame(model, matrix[train][hold_idx], EDIT_TRAIN_CLASSES)
        pred = _apply_confidence(oof, EDIT_TRAIN_CLASSES, 0.0)
        scores[name] = {"macro_f1": float(f1_score(labels[train], pred, labels=EDIT_TRAIN_CLASSES,
                                                   average="macro", zero_division=0)),
                        "n": int(train.size), "n_groups": n_train_groups, "cv_folds": folds}
    chosen_name = sorted(scores, key=lambda n: (-scores[n]["macro_f1"], n))[0]
    chosen = candidate_pipelines(seed, include_hist=include_hist)[chosen_name]
    chosen.fit(matrix[train], labels[train])

    val_groups = sorted(set(group_labels[val].tolist()))
    if len(val_groups) < 2 or len(set(labels[val].tolist())) < 2:
        raise ValueError("validation groups cannot support grouped sigmoid calibration; provide more sessions")
    val_folds = list(GroupKFold(n_splits=min(3, len(val_groups))).split(matrix[val], labels[val], group_labels[val]))
    calibrated = CalibratedClassifierCV(estimator=clone(chosen), method="sigmoid", cv=val_folds)
    calibrated.fit(matrix[val], labels[val])

    val_proba = _proba_frame(calibrated, matrix[val], EDIT_TRAIN_CLASSES)
    candidates = []
    for threshold in np.linspace(0.30, 0.90, 13):
        pred = _apply_confidence(val_proba, EDIT_TRAIN_CLASSES, float(threshold))
        macro = f1_score(labels[val], pred, labels=EDIT_OUTPUT_CLASSES, average="macro", zero_division=0)
        candidates.append((-float(macro), float(threshold)))
    confidence_threshold = float(min(candidates)[1])

    test_proba = _proba_frame(calibrated, matrix[test], EDIT_TRAIN_CLASSES)
    test_pred = _apply_confidence(test_proba, EDIT_TRAIN_CLASSES, confidence_threshold)
    test_block = _classification_block(labels[test], test_pred, EDIT_OUTPUT_CLASSES)
    test_block["uncertain_fraction"] = proportion(
        int(np.count_nonzero(test_pred == UNCERTAIN)), int(test.size))
    test_block["max_proba_mean"] = float(test_proba.max(axis=1).mean()) if test.size else 0.0

    trained_on = {
        "n_train_groups": n_train_groups,
        "n_val_groups": len(val_groups),
        "n_test_groups": len(set(group_labels[test].tolist())),
        "n_train_samples": int(train.size), "n_val_samples": int(val.size),
        "n_test_samples": int(test.size),
        "data_kinds": [str(k) for k in data_kinds],
        "seed": int(seed), "sklearn_version": sklearn.__version__,
        "numpy_version": np.__version__, "algorithm_version": "0.1.0",
        "group_key": "session_id",
        "class_counts": {c: int(np.count_nonzero(labels == c)) for c in EDIT_TRAIN_CLASSES},
        "class_group_counts": counts, "chosen_candidate": chosen_name,
    }
    metrics = {"cv_comparison": scores,
               "validation_threshold": {"confidence_threshold": confidence_threshold, "n": int(val.size)},
               "test": test_block, "event_tolerance_s": float(tolerance_s),
               "calibration": {"method": "sigmoid", "cv": "grouped precomputed splits on validation groups",
                               "n_val": int(val.size)}}
    model = TrainedModel(
        pipeline=calibrated, feature_names=names, classes=list(EDIT_TRAIN_CLASSES),
        threshold_usable=0.0, metrics=metrics, trained_on=trained_on, model_card={},
        kind="edit", model_version=_version("edit", seed, names),
        confidence_threshold=confidence_threshold,
    )
    model.model_card = build_model_card(model, model_name="samay_edit_model")
    return model


def predict_edit(model: TrainedModel, features: dict) -> dict:
    """Advisory prediction for one candidate event (never a verdict)."""
    if model.kind != "edit":
        raise ValueError(f"expected an edit model, got kind={model.kind!r}")
    matrix = to_matrix([features], model.feature_names)
    proba = _proba_frame(model.pipeline, matrix, model.classes)[0]
    predicted = str(_apply_confidence(proba[None, :], model.classes, model.confidence_threshold)[0])
    return {
        "probs": {label: float(proba[i]) for i, label in enumerate(model.classes)},
        "predicted": predicted,
        "advisory": True,
        "model_version": model.model_version,
        "confidence_threshold": float(model.confidence_threshold),
        "trained_on_data_kinds": list(model.trained_on.get("data_kinds", [])),
    }


def evaluate_event_level(
    predictions: Sequence[dict],
    *,
    tolerance_s: float = DEFAULT_EVENT_TOLERANCE_S,
) -> dict:
    """Event-level scores per recording, with an explicit tolerance.

    Args:
        predictions: one dict per recording with keys ``recording_id``,
            ``pred`` (list of (t_start_s, t_end_s)), ``truth`` (list of dicts with
            type/t_start_s/t_end_s), ``duration_s`` and ``edit_free`` (bool).
        tolerance_s: declared before scoring and echoed in the result.

    Returns:
        dict with per-recording match results, aggregate precision/recall/F1 and
        false alarms per minute on edit-free recordings (with denominators).
    """
    if not np.isfinite(tolerance_s) or tolerance_s < 0:
        raise ValueError(f"tolerance_s must be finite and >= 0, got {tolerance_s!r}")
    per_recording = []
    tp = fp = fn = 0
    clean_false = 0
    clean_seconds = 0.0
    for item in predictions:
        truth = [TruthEvent(float(e["t_start_s"]), float(e["t_end_s"]), str(e["type"]))
                 for e in item.get("truth", [])]
        scored = match_events(list(item.get("pred", [])), truth, tolerance_s)
        tp += scored["tp"]; fp += scored["fp"]; fn += scored["fn"]
        per_recording.append({"recording_id": item.get("recording_id", ""), **scored})
        if item.get("edit_free"):
            clean_false += scored["fp"]
            clean_seconds += float(item.get("duration_s", 0.0))
    scores = event_scores(tp, fp, fn)
    return {
        "tolerance_s": float(tolerance_s),
        "scores": scores,
        "per_recording": per_recording,
        "n_recordings": len(per_recording),
        "false_alarms_edit_free": {
            "n_false": int(clean_false), "total_duration_s": float(clean_seconds),
            "total_duration_min": float(clean_seconds / 60.0),
            "per_minute": false_alarms_per_minute(clean_false, clean_seconds),
            "n_recordings": sum(1 for i in predictions if i.get("edit_free")),
        },
    }
