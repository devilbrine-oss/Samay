"""B8 tests: Model A protocol, calibration, advisory-only behaviour."""
from __future__ import annotations

import numpy as np
import pytest
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline

from app.ml.features import FEATURE_NAMES_QUALITY
from app.ml.quality_model import (
    QUALITY_CLASSES,
    candidate_pipelines,
    deterministic_quality_baseline,
    predict_quality,
    train_quality_model,
)
from app.schemas.science import QualityResult


def test_train_protocol_metrics_and_denominators(quality_table) -> None:
    X, y, groups = quality_table
    model = train_quality_model(X, y, groups, seed=42, data_kinds=("synthetic",),
                                cv_splits=3, include_hist=False)
    assert model.classes == QUALITY_CLASSES
    assert 0.0 <= model.threshold_usable <= 1.0
    test = model.metrics["test"]
    assert test["n"] == sum(1 for _ in test["confusion_matrix"]) or test["n"] > 0
    assert test["accuracy"]["n"] == test["n"]
    for label in QUALITY_CLASSES:
        block = test["per_class"][label]
        assert block["recall_ci"]["n"] == block["support"]
        assert 0.0 <= block["precision"] <= 1.0 and 0.0 <= block["f1"] <= 1.0
    fau = test["unusable_predicted_usable"]
    assert fau["n"] == test["per_class"]["unusable"]["support"]
    assert 0.0 <= fau["wilson_lo"] <= fau["rate"] <= fau["wilson_hi"] <= 1.0
    assert set(model.metrics["cv_comparison"]) == {"logreg", "random_forest"}
    comparison = model.metrics["baseline_comparison"]
    assert "verdict" in comparison and isinstance(comparison["adopted"], bool)
    assert comparison["verdict"]  # states adoption or "NO IMPROVEMENT" plainly
    assert model.trained_on["n_train_groups"] > 0
    assert model.trained_on["data_kinds"] == ["synthetic"]
    assert model.trained_on["sklearn_version"]
    assert "synthetic" in " ".join(model.model_card["warnings"]).lower()


def test_probabilities_are_valid_and_advisory(quality_table) -> None:
    X, y, groups = quality_table
    model = train_quality_model(X, y, groups, seed=1, data_kinds=("synthetic",),
                                cv_splits=3, include_hist=False)
    features = dict(zip(FEATURE_NAMES_QUALITY, X[0]))
    out = predict_quality(model, features)
    total = out["p_usable"] + out["p_weak"] + out["p_unusable"]
    assert total == pytest.approx(1.0, abs=1e-9)
    for key in ("p_usable", "p_weak", "p_unusable"):
        assert 0.0 <= out[key] <= 1.0
    assert out["advisory"] is True and out["predicted"] in QUALITY_CLASSES
    assert out["trained_on_data_kinds"] == ["synthetic"]

    # filling QualityResult.ml_quality must never touch the deterministic class
    result = QualityResult(quality_class="unusable", enf_detected=False,
                           algorithm_version="0.1.0", config_hash="abc")
    before = result.model_dump()
    result.ml_quality = out
    assert result.quality_class == "unusable"
    assert result.model_dump()["quality_class"] == before["quality_class"]
    assert result.ml_quality["advisory"] is True


def test_imputation_is_inside_the_pipeline_and_uses_train_only() -> None:
    rng = np.random.default_rng(0)
    train = rng.normal(0.0, 1.0, (40, len(FEATURE_NAMES_QUALITY)))
    pipeline = candidate_pipelines(0, include_hist=False)["logreg"]
    assert isinstance(pipeline, Pipeline)
    assert isinstance(pipeline.named_steps["impute"], SimpleImputer)
    assert pipeline.named_steps["impute"].strategy == "median"
    assert pipeline.named_steps["impute"].add_indicator is True
    pipeline.fit(train, ["usable", "weak"] * 20)
    train_median = float(np.median(train[:, 0]))
    assert pipeline.named_steps["impute"].statistics_[0] == pytest.approx(train_median)

    test = rng.normal(0.0, 1.0, (10, len(FEATURE_NAMES_QUALITY))) + 1000.0
    test[0, 0] = np.nan  # NaN only in test
    transformed = pipeline.named_steps["impute"].transform(test)
    assert pipeline.named_steps["impute"].statistics_[0] == pytest.approx(train_median)
    assert transformed[0, 0] == pytest.approx(train_median)  # train statistic, not test


def test_deterministic_baseline_uses_quality_config() -> None:
    good = {"snr_db_median_mean": 12.0, "valid_window_fraction": 0.95, "duration_s": 300.0,
            "clipping_ratio": 0.0, "harmonic_consistency_mhz": 2.0}
    quiet = dict(good, snr_db_median_mean=5.0)
    bad = dict(good, snr_db_median_mean=-5.0, valid_window_fraction=0.1)
    assert deterministic_quality_baseline([good, quiet, bad]) == ["usable", "weak", "unusable"]


def test_training_validation_errors(quality_table) -> None:
    X, y, groups = quality_table
    with pytest.raises(ValueError, match="length mismatch"):
        train_quality_model(X, y[:-1], groups)
    with pytest.raises(ValueError, match="outside"):
        train_quality_model(X, ["genuine"] * len(y), groups)
    with pytest.raises(ValueError, match="two quality classes"):
        train_quality_model(X, ["usable"] * len(y), groups)
    with pytest.raises(ValueError, match="at least 3"):
        train_quality_model(X[:6], y[:6], ["a", "a", "a", "b", "b", "b"])
