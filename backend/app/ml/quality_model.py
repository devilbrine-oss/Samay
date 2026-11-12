"""Model A — advisory ENF quality class (usable / weak / unusable), B8.

Discipline: grouped CV on TRAIN groups only for model selection; threshold and
probability calibration on VAL groups; the TEST groups are scored exactly once.
Imputation lives inside the Pipeline, so no test statistic can reach the fit.

The output is ADVISORY. It fills ``QualityResult.ml_quality`` and never changes
``quality_class``: the deterministic gate remains authoritative.
"""
from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

import numpy as np
import sklearn
from sklearn.base import clone
from sklearn.calibration import CalibratedClassifierCV
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, confusion_matrix, f1_score, precision_recall_fscore_support
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from app.ml.dataset import SPLITS, split_group_labels
from app.ml.features import FEATURE_NAMES_QUALITY, to_matrix
from app.ml.model_card import build_model_card, proportion
from app.physics.config import ALGORITHM_VERSION, QualityConfig

logger = logging.getLogger(__name__)

QUALITY_CLASSES: list[str] = ["usable", "weak", "unusable"]
COSTLY_ERROR = "unusable_predicted_usable"
FAU_TOLERANCE: float = 0.02  # macro-F1 may only be traded for <= 2 pp more costly errors


@dataclass
class TrainedModel:
    """Shared container for Model A and Model B."""
    pipeline: Any
    feature_names: list[str]
    classes: list[str]
    threshold_usable: float
    metrics: dict
    trained_on: dict
    model_card: dict
    kind: str = "quality"
    model_version: str = ""
    confidence_threshold: float = 0.0
    extra: dict = field(default_factory=dict)


def _imputer() -> SimpleImputer:
    return SimpleImputer(strategy="median", add_indicator=True)


def candidate_pipelines(seed: int, *, include_hist: bool = True) -> dict[str, Pipeline]:
    """The three candidates compared by grouped CV (imputer always first)."""
    models: dict[str, Pipeline] = {
        "logreg": Pipeline([
            ("impute", _imputer()), ("scale", StandardScaler()),
            ("clf", LogisticRegression(max_iter=2000, class_weight="balanced", random_state=seed)),
        ]),
        "random_forest": Pipeline([
            ("impute", _imputer()),
            ("clf", RandomForestClassifier(n_estimators=200, class_weight="balanced",
                                           random_state=seed, n_jobs=1)),
        ]),
    }
    if include_hist:
        models["hist_gradient_boosting"] = Pipeline([
            ("impute", _imputer()),
            ("clf", HistGradientBoostingClassifier(random_state=seed, max_iter=200)),
        ])
    return models


def _proba_frame(pipeline: Any, X: np.ndarray, classes: Sequence[str]) -> np.ndarray:
    """Probabilities aligned to ``classes`` (missing classes get 0)."""
    proba = pipeline.predict_proba(X)
    seen = list(getattr(pipeline, "classes_", []))
    out = np.zeros((X.shape[0], len(classes)), dtype=np.float64)
    for j, label in enumerate(classes):
        if label in seen:
            out[:, j] = proba[:, seen.index(label)]
    return out


def _apply_threshold(proba: np.ndarray, classes: Sequence[str], threshold: float) -> np.ndarray:
    """Predict ``usable`` only when P(usable) >= threshold; else argmax of the rest."""
    usable = classes.index("usable")
    rest = [i for i, c in enumerate(classes) if c != "usable"]
    labels = np.asarray(classes, dtype=object)
    choice = np.asarray(rest, dtype=int)[np.argmax(proba[:, rest], axis=1)]
    choice = np.where(proba[:, usable] >= threshold, usable, choice)
    return labels[choice]


def _fau_rate(y_true: np.ndarray, y_pred: np.ndarray) -> dict:
    mask = y_true == "unusable"
    return proportion(int(np.count_nonzero(y_pred[mask] == "usable")), int(mask.sum()))


def _classification_block(y_true: np.ndarray, y_pred: np.ndarray, classes: Sequence[str]) -> dict:
    precision, recall, f1, support = precision_recall_fscore_support(
        y_true, y_pred, labels=list(classes), zero_division=0)
    matrix = confusion_matrix(y_true, y_pred, labels=list(classes))
    per_class = {
        label: {"precision": float(precision[i]), "recall": float(recall[i]),
                "f1": float(f1[i]), "support": int(support[i]),
                "recall_ci": proportion(int(round(recall[i] * support[i])), int(support[i])),
                "small_sample": bool(support[i] < 30)}
        for i, label in enumerate(classes)
    }
    return {
        "macro_f1": float(f1_score(y_true, y_pred, labels=list(classes), average="macro", zero_division=0)),
        "per_class": per_class,
        "confusion_matrix": {t: {p: int(matrix[i, j]) for j, p in enumerate(classes)}
                             for i, t in enumerate(classes)},
        "n": int(len(y_true)),
        "accuracy": proportion(int(np.count_nonzero(y_true == y_pred)), int(len(y_true))),
    }


def _reliability(y_true: np.ndarray, proba: np.ndarray, classes: Sequence[str],
                 n_bins: int = 10) -> dict:
    index = classes.index("usable")
    truth = (y_true == "usable").astype(int)
    p = np.clip(proba[:, index], 0.0, 1.0)
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    bins = []
    ece = 0.0
    for i in range(n_bins):
        mask = (p >= edges[i]) & (p < edges[i + 1] if i < n_bins - 1 else p <= edges[i + 1])
        n = int(mask.sum())
        mean_p = float(p[mask].mean()) if n else 0.0
        observed = float(truth[mask].mean()) if n else 0.0
        bins.append({"bin_lo": float(edges[i]), "bin_hi": float(edges[i + 1]), "n": n,
                     "mean_predicted": mean_p, "observed": proportion(int(truth[mask].sum()), n)})
        if n:
            ece += (n / len(p)) * abs(mean_p - observed)
    return {
        "target_class": "usable",
        "bins": bins,
        "expected_calibration_error": float(ece),
        "brier_usable": float(brier_score_loss(truth, p)) if len(p) else 0.0,
        "brier_multiclass": float(np.mean(np.sum(
            (proba - np.eye(len(classes))[[classes.index(y) for y in y_true]]) ** 2, axis=1)))
        if len(y_true) else 0.0,
        "n": int(len(y_true)),
    }


def deterministic_quality_baseline(features: Sequence[dict],
                                   cfg: Optional[QualityConfig] = None) -> list[str]:
    """The QualityConfig threshold gate, for comparison ONLY (never production).

    Uses the same knobs as the deterministic gate. Missing features are treated
    as failing the corresponding test (conservative), never imputed.
    """
    gate = cfg if cfg is not None else QualityConfig()
    out: list[str] = []
    for row in features:
        snr = float(row.get("snr_db_median_mean", np.nan))
        valid = float(row.get("valid_window_fraction", np.nan))
        duration = float(row.get("duration_s", np.nan))
        clipping = float(row.get("clipping_ratio", np.nan))
        consistency = float(row.get("harmonic_consistency_mhz", np.nan))
        unusable = (not np.isfinite(valid) or valid < gate.valid_fraction_weak
                    or not np.isfinite(duration) or duration < gate.min_usable_duration_s
                    or not np.isfinite(snr) or snr < gate.snr_weak_db
                    or (np.isfinite(clipping) and clipping > gate.max_clipping_ratio))
        usable = (not unusable and valid >= gate.valid_fraction_usable
                  and snr >= gate.snr_usable_db
                  and (not np.isfinite(consistency)
                       or consistency <= gate.harmonic_disagreement_max_hz * 1000.0))
        out.append("unusable" if unusable else ("usable" if usable else "weak"))
    return out


def _version(kind: str, seed: int, names: Sequence[str]) -> str:
    blob = f"{kind}|{ALGORITHM_VERSION}|{sklearn.__version__}|{seed}|{','.join(names)}"
    return f"{kind}-{ALGORITHM_VERSION}-{hashlib.sha256(blob.encode()).hexdigest()[:8]}"


def train_quality_model(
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
    quality_config: Optional[QualityConfig] = None,
) -> TrainedModel:
    """Train, calibrate and evaluate Model A under the grouped protocol.

    Args:
        X: (n, d) matrix or list of feature dicts (FEATURE_NAMES_QUALITY order).
        y: quality labels from objective criteria / manual review.
        groups: session ids (one recording per row; windows share a session).
        seed: determinism seed for splits and estimators.
        feature_names: defaults to FEATURE_NAMES_QUALITY.
        data_kinds: provenance of the corpus, e.g. ("synthetic",).
        cv_splits: max grouped CV folds on the training groups.
        include_hist: also compare HistGradientBoostingClassifier.
        test_fraction/val_fraction: proportions of GROUPS.
        quality_config: gate used for the deterministic baseline comparison.

    Returns:
        TrainedModel with metrics (denominators + Wilson CIs), calibration data,
        the deterministic-baseline comparison and an explicit adoption verdict.

    Raises:
        ValueError: bad shapes/labels, fewer than 3 groups, or a validation set
            that cannot support grouped sigmoid calibration.
    """
    names = list(feature_names) if feature_names is not None else list(FEATURE_NAMES_QUALITY)
    matrix = to_matrix(X, names) if not isinstance(X, np.ndarray) else np.asarray(X, dtype=np.float64)
    labels = np.asarray(list(y), dtype=object)
    group_labels = np.asarray([str(g) for g in groups], dtype=object)
    if matrix.shape[0] != labels.size or labels.size != group_labels.size:
        raise ValueError(f"length mismatch: X={matrix.shape[0]}, y={labels.size}, groups={group_labels.size}")
    if matrix.shape[1] != len(names):
        raise ValueError(f"X has {matrix.shape[1]} columns but {len(names)} feature names")
    unknown = sorted(set(labels.tolist()) - set(QUALITY_CLASSES))
    if unknown:
        raise ValueError(f"labels outside {QUALITY_CLASSES}: {unknown}")
    if len(set(labels.tolist())) < 2:
        raise ValueError("need at least two quality classes to train")

    idx = split_group_labels(group_labels.tolist(), test_fraction=test_fraction,
                             val_fraction=val_fraction, seed=seed)
    train, val, test = idx["train"], idx["val"], idx["test"]
    n_train_groups = len(set(group_labels[train].tolist()))
    folds = max(2, min(int(cv_splits), n_train_groups))

    scores: dict[str, dict] = {}
    for name, pipeline in candidate_pipelines(seed, include_hist=include_hist).items():
        oof = np.zeros((train.size, len(QUALITY_CLASSES)), dtype=np.float64)
        covered = np.zeros(train.size, dtype=bool)
        for fit_idx, hold_idx in GroupKFold(n_splits=folds).split(matrix[train], labels[train], group_labels[train]):
            model = clone(pipeline)
            model.fit(matrix[train][fit_idx], labels[train][fit_idx])
            oof[hold_idx] = _proba_frame(model, matrix[train][hold_idx], QUALITY_CLASSES)
            covered[hold_idx] = True
        pred = _apply_threshold(oof, QUALITY_CLASSES, 0.5)
        scores[name] = {
            "macro_f1": float(f1_score(labels[train], pred, labels=QUALITY_CLASSES,
                                       average="macro", zero_division=0)),
            COSTLY_ERROR: _fau_rate(labels[train], pred),
            "n": int(train.size), "n_groups": n_train_groups, "cv_folds": folds,
        }
        logger.info("CV %s: macro_f1=%.3f fau=%s", name, scores[name]["macro_f1"],
                    scores[name][COSTLY_ERROR])

    min_fau = min(s[COSTLY_ERROR]["rate"] for s in scores.values())
    eligible = [n for n, s in scores.items() if s[COSTLY_ERROR]["rate"] <= min_fau + FAU_TOLERANCE]
    chosen_name = sorted(eligible, key=lambda n: (-scores[n]["macro_f1"], n))[0]
    chosen = candidate_pipelines(seed, include_hist=include_hist)[chosen_name]
    chosen.fit(matrix[train], labels[train])

    val_groups = sorted(set(group_labels[val].tolist()))
    if len(val_groups) < 2 or len(set(labels[val].tolist())) < 2:
        raise ValueError(
            "validation groups cannot support grouped sigmoid calibration "
            f"(groups={len(val_groups)}, classes={sorted(set(labels[val].tolist()))}); "
            "provide more validation sessions"
        )
    val_folds = list(GroupKFold(n_splits=min(3, len(val_groups))).split(
        matrix[val], labels[val], group_labels[val]))
    calibrated = CalibratedClassifierCV(estimator=clone(chosen), method="sigmoid", cv=val_folds)
    calibrated.fit(matrix[val], labels[val])

    val_proba = _proba_frame(calibrated, matrix[val], QUALITY_CLASSES)
    grid = np.linspace(0.05, 0.95, 19)
    val_scores = []
    for threshold in grid:
        pred = _apply_threshold(val_proba, QUALITY_CLASSES, float(threshold))
        val_scores.append((
            _fau_rate(labels[val], pred)["rate"],
            -float(f1_score(labels[val], pred, labels=QUALITY_CLASSES, average="macro", zero_division=0)),
            float(threshold),
        ))
    threshold_usable = float(min(val_scores)[2])

    test_proba = _proba_frame(calibrated, matrix[test], QUALITY_CLASSES)
    test_pred = _apply_threshold(test_proba, QUALITY_CLASSES, threshold_usable)
    test_block = _classification_block(labels[test], test_pred, QUALITY_CLASSES)
    test_block[COSTLY_ERROR] = _fau_rate(labels[test], test_pred)
    calibration = _reliability(labels[test], test_proba, QUALITY_CLASSES)

    rows = [dict(zip(names, row)) for row in matrix[test]]
    baseline_pred = np.asarray(deterministic_quality_baseline(rows, quality_config), dtype=object)
    baseline_block = _classification_block(labels[test], baseline_pred, QUALITY_CLASSES)
    baseline_block[COSTLY_ERROR] = _fau_rate(labels[test], baseline_pred)
    improves = (test_block["macro_f1"] > baseline_block["macro_f1"]
                and test_block[COSTLY_ERROR]["rate"] <= baseline_block[COSTLY_ERROR]["rate"])
    verdict = ("ADOPT (advisory only): ML improves macro-F1 without increasing unusable-as-usable errors."
               if improves else
               "NO IMPROVEMENT over the deterministic QualityConfig baseline — keep the deterministic gate.")
    comparison = {"ml": {"macro_f1": test_block["macro_f1"], COSTLY_ERROR: test_block[COSTLY_ERROR]},
                  "deterministic_baseline": {"macro_f1": baseline_block["macro_f1"],
                                             COSTLY_ERROR: baseline_block[COSTLY_ERROR]},
                  "adopted": bool(improves), "verdict": verdict,
                  "n_test": int(test.size)}

    trained_on = {
        "n_train_groups": n_train_groups,
        "n_val_groups": len(val_groups),
        "n_test_groups": len(set(group_labels[test].tolist())),
        "n_train_samples": int(train.size), "n_val_samples": int(val.size),
        "n_test_samples": int(test.size),
        "data_kinds": [str(k) for k in data_kinds],
        "seed": int(seed), "sklearn_version": sklearn.__version__,
        "numpy_version": np.__version__, "algorithm_version": ALGORITHM_VERSION,
        "group_key": "session_id",
        "class_counts": {c: int(np.count_nonzero(labels == c)) for c in QUALITY_CLASSES},
        "chosen_candidate": chosen_name,
    }
    metrics = {"cv_comparison": scores, "validation_threshold": {
                   "threshold_usable": threshold_usable, "n": int(val.size),
                   "grid": [float(t) for t in grid]},
               "test": test_block, "calibration": calibration,
               "baseline_comparison": comparison}
    model = TrainedModel(
        pipeline=calibrated, feature_names=names, classes=list(QUALITY_CLASSES),
        threshold_usable=threshold_usable, metrics=metrics, trained_on=trained_on,
        model_card={}, kind="quality", model_version=_version("quality", seed, names),
    )
    model.model_card = build_model_card(model, model_name="samay_quality_model")
    logger.info("quality model: %s", verdict)
    return model


def predict_quality(model: TrainedModel, features: dict) -> dict:
    """Advisory prediction for one recording. NEVER changes ``quality_class``."""
    if model.kind != "quality":
        raise ValueError(f"expected a quality model, got kind={model.kind!r}")
    matrix = to_matrix([features], model.feature_names)
    proba = _proba_frame(model.pipeline, matrix, model.classes)[0]
    probabilities = {label: float(proba[i]) for i, label in enumerate(model.classes)}
    predicted = str(_apply_threshold(proba[None, :], model.classes, model.threshold_usable)[0])
    return {
        "p_usable": probabilities.get("usable", 0.0),
        "p_weak": probabilities.get("weak", 0.0),
        "p_unusable": probabilities.get("unusable", 0.0),
        "predicted": predicted,
        "advisory": True,
        "model_version": model.model_version,
        "trained_on_data_kinds": list(model.trained_on.get("data_kinds", [])),
        "threshold_usable": float(model.threshold_usable),
    }
