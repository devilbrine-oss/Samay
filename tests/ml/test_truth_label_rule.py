"""No label leakage: the quality label is a function of generation truth only.

The demo used to label recordings with ``_objective_quality_label(snr_db, features)``
— a threshold over the *same* measured features the model sees, so any model simply
re-learned the threshold. These tests pin the replacement rule: its inputs are the
generator's truth, and no measured feature can be substituted for them.
"""
from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest

from app.experiments.ml_synthetic_demo import TRUTH_LABEL_RULE, truth_quality_label

# Feature names the model actually consumes; none of them may be a labeller input.
MEASURED = ("valid_window_fraction", "snr_db", "harmonic_snr_db", "n_valid_windows",
            "feature_vector", "features", "quality_result")
FORBIDDEN = ("authentic", "fake", "genuine", "tampered", "verdict")


def test_rule_is_documented_in_one_place() -> None:
    assert set(TRUTH_LABEL_RULE) >= {"source", "unusable", "weak", "usable"}
    assert "generation truth" in TRUTH_LABEL_RULE["source"]
    assert "measured feature" in TRUTH_LABEL_RULE["source"]


def test_labeller_accepts_only_generation_truth() -> None:
    params = set(inspect.signature(truth_quality_label).parameters)
    assert params == {"enf_to_noise_db", "duration_s", "enf_present", "clipped_fraction"}
    assert not params & set(MEASURED), "a measured feature would leak the label"


def test_measured_features_cannot_change_the_label() -> None:
    """Same truth, wildly different measurements: the label must not move."""
    truth = dict(enf_to_noise_db=12.0, duration_s=90.0)
    baseline = truth_quality_label(**truth)
    noisy = dict(truth, valid_window_fraction=0.01, snr_db=-5.0, quality_result=object())
    # Extra measured values are not parameters at all: they cannot be passed.
    with pytest.raises(TypeError):
        truth_quality_label(**noisy)  # type: ignore[arg-type]
    assert truth_quality_label(**truth) == baseline == "usable"


def test_rule_boundaries() -> None:
    assert truth_quality_label(enf_to_noise_db=None, duration_s=90.0) == "unusable"
    assert truth_quality_label(enf_to_noise_db=12.0, duration_s=90.0, enf_present=False) == "unusable"
    assert truth_quality_label(enf_to_noise_db=2.9, duration_s=90.0) == "unusable"
    assert truth_quality_label(enf_to_noise_db=3.0, duration_s=90.0) == "weak"
    assert truth_quality_label(enf_to_noise_db=7.9, duration_s=90.0) == "weak"
    assert truth_quality_label(enf_to_noise_db=8.0, duration_s=59.9) == "weak"
    assert truth_quality_label(enf_to_noise_db=8.0, duration_s=60.0) == "usable"
    assert truth_quality_label(enf_to_noise_db=8.0, duration_s=90.0, clipped_fraction=0.02) == "weak"


def test_per_harmonic_truth_uses_the_best_harmonic() -> None:
    assert truth_quality_label(enf_to_noise_db=[-14.0, 9.5], duration_s=90.0) == "usable"
    assert truth_quality_label(enf_to_noise_db=[-14.0, 2.0], duration_s=90.0) == "unusable"


def test_labels_stay_inside_the_closed_vocabulary() -> None:
    for snr in (-20.0, 0.0, 5.0, 20.0):
        label = truth_quality_label(enf_to_noise_db=snr, duration_s=90.0)
        assert label in {"usable", "weak", "unusable"}
        assert not any(word in label for word in FORBIDDEN)


def test_the_old_leaky_labeller_is_gone() -> None:
    source = Path("backend/app/experiments/ml_synthetic_demo.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    names = {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    assert "_objective_quality_label" not in names
    module = ast.get_docstring(tree) or ""
    assert "generator truth" in module.lower()
