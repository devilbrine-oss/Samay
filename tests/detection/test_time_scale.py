"""Tests for app.detection.time_scale."""
from __future__ import annotations

import numpy as np
import pytest

from app.detection.time_scale import estimate_time_scale, harmonic_ratio_check


def test_sped_up_trace():
    rng = np.random.default_rng(0)
    n = 300
    f0 = rng.normal(50.0, 0.005, n) * 1.02
    v = np.ones(n, dtype=bool)
    a_hat, sigma_a = estimate_time_scale(f0, v, None)
    assert abs(a_hat - 1.02) < 3 * sigma_a, (a_hat, sigma_a)


def test_unmodified_trace():
    rng = np.random.default_rng(1)
    n = 300
    f0 = rng.normal(50.0, 0.005, n)
    v = np.ones(n, dtype=bool)
    a_hat, sigma_a = estimate_time_scale(f0, v, None)
    assert abs(a_hat - 1.0) < 0.005, (a_hat, sigma_a)


def test_too_short_returns_inf_sigma():
    f0 = np.array([50.0, 50.01, 50.02])
    v = np.ones(3, dtype=bool)
    a_hat, sigma_a = estimate_time_scale(f0, v, None)
    assert a_hat == 1.0
    assert not np.isfinite(sigma_a)


def test_invalid_only_returns_inf():
    f0 = np.full(50, np.nan)
    v = np.zeros(50, dtype=bool)
    a_hat, sigma_a = estimate_time_scale(f0, v, None)
    assert a_hat == 1.0
    assert not np.isfinite(sigma_a)


def test_harmonic_ratio_check_consistent():
    k2 = np.full(200, 100.0)
    k3 = np.full(200, 150.0)
    k4 = np.full(200, 200.0)
    res = harmonic_ratio_check({2: k2, 3: k3, 4: k4})
    # All ratios should agree: 100/2 = 150/3 = 200/4 = 50
    for k, err in res.items():
        assert err < 1e-9, f"k={k} err={err}"


def test_harmonic_ratio_check_inconsistent():
    k2 = np.full(200, 100.0)
    k3 = np.full(200, 151.5)  # 50.5 vs 50 — off by 1%
    res = harmonic_ratio_check({2: k2, 3: k3})
    # The metric is |f_k/k - median consensus| / consensus. With TWO harmonics the
    # consensus is their midpoint, so each deviation is exactly half the injected
    # disagreement around the midpoint 50.25 Hz: 0.25/50.25 = 0.004975.
    assert max(res.values()) == pytest.approx(0.25 / 50.25, rel=1e-12)
    assert max(res.values()) > 0.0049


def test_harmonic_ratio_insufficient_data():
    res = harmonic_ratio_check({})
    assert res == {}
    res = harmonic_ratio_check({2: np.full(10, 100.0)})
    assert res == {}
