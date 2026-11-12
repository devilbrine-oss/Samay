"""Tests for app.detection.frequency_changes."""
from __future__ import annotations

import numpy as np
import pytest

from app.detection.frequency_changes import (
    first_difference,
    jump_candidates,
    robust_baseline,
    standardized_residual,
)


def test_first_difference_basic():
    f = np.array([50.0, 50.1, 50.2, 50.3])
    v = np.ones(4, dtype=bool)
    d, dv = first_difference(f, v)
    assert np.isnan(d[0])
    np.testing.assert_allclose(d[1:], [0.1, 0.1, 0.1], atol=1e-12)
    assert dv.tolist() == [False, True, True, True]


def test_first_difference_gap_not_bridged():
    f = np.array([50.0, 50.1, np.nan, np.nan, 50.2, 50.3])
    v = np.array([True, True, False, False, True, True])
    d, dv = first_difference(f, v)
    # d[2] (into the gap) is NaN, d[3] (both invalid) is NaN, d[4] (out of gap) is NaN
    assert np.isnan(d[2]) and np.isnan(d[3]) and np.isnan(d[4])
    assert not dv[2] and not dv[3] and not dv[4]
    # no residual across the gap
    assert not dv[4] or np.isnan(d[4])


def test_first_difference_length_one_and_zero():
    d, dv = first_difference(np.array([50.0]), np.array([True]))
    assert d.shape == (1,) and dv.shape == (1,) and np.isnan(d[0]) and not dv[0]
    d, dv = first_difference(np.array([]), np.array([], dtype=bool))
    assert d.shape == (0,) and dv.shape == (0,)


def test_robust_baseline_survives_outliers():
    rng = np.random.default_rng(0)
    n = 1000
    d = rng.normal(0.0, 0.01, n)
    outlier_idx = rng.choice(n, 50, replace=False)
    d[outlier_idx] = rng.choice([-1.0, 1.0], 50)
    dv = np.ones(n, dtype=bool)
    mu_r, sigma_r = robust_baseline(d, dv, mode="robust")
    mu_g, sigma_g = robust_baseline(d, dv, mode="gaussian")
    # Robust sigma stays near 0.01; Gaussian sigma is inflated by ~5% outliers
    assert abs(sigma_r - 0.01) < 0.002, f"robust sigma = {sigma_r:.4f}"
    assert sigma_g > 2.0 * sigma_r


def test_robust_baseline_empty_returns_floor():
    mu, sigma = robust_baseline(np.array([np.nan, np.nan]),
                                np.zeros(2, dtype=bool), mode="robust")
    assert mu == 0.0
    assert sigma == pytest.approx(1e-6)


def test_robust_baseline_bad_mode():
    with pytest.raises(ValueError):
        robust_baseline(np.zeros(5), np.ones(5, bool), mode="weird")


def test_standardized_residual_basic():
    d = np.array([0.01, 0.02, np.nan, 0.0, -0.01])
    dv = np.array([True, True, False, True, True])
    r = standardized_residual(d, dv, mu_d=0.0, sigma_d=0.01)
    np.testing.assert_allclose(r[:2], [1.0, 2.0], atol=1e-12)
    assert np.isnan(r[2])
    assert r[3] == pytest.approx(0.0, abs=1e-12)
    assert r[4] == pytest.approx(-1.0, abs=1e-12)


def test_jump_detection_finds_injected_step():
    rng = np.random.default_rng(1)
    n = 500
    f = np.full(n, 50.0) + rng.normal(0, 0.002, n)
    f[250] += 0.2  # step of 0.2 Hz at sample 250
    v = np.ones(n, dtype=bool)
    d, dv = first_difference(f, v)
    mu, sigma = robust_baseline(d, dv)
    r = standardized_residual(d, dv, mu, sigma)
    cand = jump_candidates(r, z_threshold=5.0)
    assert cand.size >= 1
    assert any(abs(int(c) - 250) <= 2 for c in cand), f"candidates={cand}"


def test_jump_merges_consecutive_hits():
    r = np.zeros(20)
    r[5] = 6.0
    r[6] = 8.0  # max |r| in this run is at index 6
    r[7] = 6.0
    r[15] = -9.0
    cand = jump_candidates(r, z_threshold=5.0)
    assert cand.tolist() == [6, 15]


def test_jump_ignores_nan():
    r = np.array([np.nan, np.nan, 10.0, np.nan])
    cand = jump_candidates(r, z_threshold=5.0)
    assert cand.tolist() == [2]


def test_jump_below_threshold_empty():
    r = np.array([0.1, -0.2, 0.3])
    assert jump_candidates(r, z_threshold=5.0).size == 0
