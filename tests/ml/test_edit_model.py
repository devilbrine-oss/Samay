"""B8 tests: Model B refusal, uncertain output, event-level scoring."""
from __future__ import annotations

import numpy as np
import pytest

from app.ml.edit_model import (
    EDIT_OUTPUT_CLASSES,
    EDIT_TRAIN_CLASSES,
    class_group_counts,
    evaluate_event_level,
    predict_edit,
    train_edit_model,
)
from app.ml.features import FEATURE_NAMES_EDIT


def test_small_class_refusal(tiny_edit_table) -> None:
    X, y, groups = tiny_edit_table
    with pytest.raises(ValueError, match="too few groups"):
        train_edit_model(X, y, groups, seed=42)
    counts = class_group_counts(y, groups)
    assert all(v == 4 for v in counts.values())


def test_uncertain_is_not_a_training_target(edit_table) -> None:
    X, y, groups = edit_table
    poisoned = list(y)
    poisoned[0] = "uncertain"
    with pytest.raises(ValueError, match="outside"):
        train_edit_model(X, poisoned, groups, seed=42, cv_splits=3, include_hist=False)


def test_train_and_predict_with_uncertain(edit_table) -> None:
    X, y, groups = edit_table
    model = train_edit_model(X, y, groups, seed=42, data_kinds=("synthetic",),
                             cv_splits=3, include_hist=False, tolerance_s=1.0)
    assert model.classes == EDIT_TRAIN_CLASSES
    assert 0.0 < model.confidence_threshold < 1.0
    assert model.metrics["event_tolerance_s"] == 1.0
    test = model.metrics["test"]
    assert set(test["confusion_matrix"]) == set(EDIT_OUTPUT_CLASSES)
    assert test["uncertain_fraction"]["n"] == test["n"]

    out = predict_edit(model, dict(zip(FEATURE_NAMES_EDIT, X[0])))
    assert out["advisory"] is True
    assert set(out["probs"]) == set(EDIT_TRAIN_CLASSES)
    assert sum(out["probs"].values()) == pytest.approx(1.0, abs=1e-9)
    assert all(0.0 <= p <= 1.0 for p in out["probs"].values())
    assert out["predicted"] in EDIT_OUTPUT_CLASSES

    # an all-NaN row is uninformative -> must be able to abstain
    abstain = predict_edit(model, {name: float("nan") for name in FEATURE_NAMES_EDIT})
    assert abstain["predicted"] in EDIT_OUTPUT_CLASSES


def test_event_level_metrics_and_false_alarms() -> None:
    contexts = [
        {"recording_id": "clean-1", "pred": [(5.0, 5.0)], "truth": [], "duration_s": 120.0,
         "edit_free": True},
        {"recording_id": "clean-2", "pred": [], "truth": [], "duration_s": 120.0, "edit_free": True},
        {"recording_id": "cut-1", "pred": [(50.0, 50.0)],
         "truth": [{"type": "cut", "t_start_s": 50.2, "t_end_s": 50.2}], "duration_s": 120.0,
         "edit_free": False},
        {"recording_id": "cut-2", "pred": [],
         "truth": [{"type": "cut", "t_start_s": 10.0, "t_end_s": 10.0}], "duration_s": 120.0,
         "edit_free": False},
    ]
    out = evaluate_event_level(contexts, tolerance_s=1.0)
    assert out["tolerance_s"] == 1.0
    assert out["scores"]["tp"] == 1 and out["scores"]["fp"] == 1 and out["scores"]["fn"] == 1
    assert out["scores"]["precision"] == pytest.approx(0.5)
    assert out["scores"]["recall"] == pytest.approx(0.5)
    far = out["false_alarms_edit_free"]
    assert far["n_false"] == 1 and far["total_duration_s"] == 240.0
    assert far["per_minute"] == pytest.approx(0.25)
    with pytest.raises(ValueError, match="tolerance_s"):
        evaluate_event_level(contexts, tolerance_s=-1.0)
