"""Tests for app.matching.correlation (masked NCC)."""
from __future__ import annotations

import time

import numpy as np
import pytest

from app.matching.correlation import masked_ncc, masked_ncc_direct


def _random_inputs(seed: int, L: int, R: int, gap_frac: float = 0.30):
    rng = np.random.default_rng(seed)
    x = rng.normal(size=L)
    y = rng.normal(size=R)
    mx = rng.random(L) >= gap_frac
    my = rng.random(R) >= gap_frac
    return x, mx, y, my


@pytest.mark.parametrize("seed", [0, 1, 2, 3, 4])
def test_fft_matches_direct(seed: int):
    x, mx, y, my = _random_inputs(seed, L=80, R=240, gap_frac=0.30)
    fast = masked_ncc(x, mx, y, my, min_overlap=5, min_valid_fraction=0.20)
    slow = masked_ncc_direct(x, mx, y, my, min_overlap=5, min_valid_fraction=0.20)
    np.testing.assert_array_equal(fast.lags, slow.lags)
    np.testing.assert_array_equal(fast.overlap, slow.overlap)

    valid_fast = np.isfinite(fast.rho)
    valid_slow = np.isfinite(slow.rho)
    np.testing.assert_array_equal(valid_fast, valid_slow)

    np.testing.assert_allclose(
        fast.rho[valid_fast], slow.rho[valid_slow], atol=1e-8, rtol=0.0
    )


def test_perfect_match_peak_is_one():
    rng = np.random.default_rng(42)
    L = 100
    R = 400
    y = rng.normal(size=R)
    lag_true = 137
    x = y[lag_true : lag_true + L].copy()
    mx = np.ones(L, dtype=bool)
    my = np.ones(R, dtype=bool)
    res = masked_ncc(x, mx, y, my, min_overlap=10, min_valid_fraction=0.0)
    idx = int(np.argmax(res.rho))
    assert res.lags[idx] == lag_true
    assert res.rho[idx] == pytest.approx(1.0, abs=1e-10)


def test_scale_and_offset_invariance():
    rng = np.random.default_rng(7)
    L, R = 90, 300
    y = rng.normal(size=R)
    lag = 50
    base = y[lag : lag + L]
    a, b = 3.7, -12.0
    x = a * base + b
    res = masked_ncc(
        x, np.ones(L, bool), y, np.ones(R, bool),
        min_overlap=5, min_valid_fraction=0.0,
    )
    idx = int(np.argmax(res.rho))
    assert res.lags[idx] == lag
    assert res.rho[idx] == pytest.approx(1.0, abs=1e-9)


def test_anti_correlated_copy_gives_minus_one():
    rng = np.random.default_rng(9)
    L, R = 60, 200
    y = rng.normal(size=R)
    lag = 30
    x = -y[lag : lag + L]
    res = masked_ncc(
        x, np.ones(L, bool), y, np.ones(R, bool),
        min_overlap=5, min_valid_fraction=0.0,
    )
    # An anti-correlated copy is the MINIMUM of rho at the true lag, so locate it
    # with argmin (argmax would find an unrelated positive fluctuation).
    idx = int(np.argmin(res.rho))
    assert res.lags[idx] == lag
    assert res.rho[idx] == pytest.approx(-1.0, abs=1e-9)


def test_constraints_produce_nan():
    x = np.arange(20, dtype=float)
    y = np.arange(40, dtype=float)
    mx = np.zeros(20, dtype=bool)
    mx[:3] = True
    my = np.ones(40, dtype=bool)
    res = masked_ncc(x, mx, y, my, min_overlap=5, min_valid_fraction=0.25)
    # At every lag overlap <= 3 < 5 ⇒ all NaN
    assert np.all(np.isnan(res.rho))
    assert np.all(res.overlap <= 3)


def test_lag_range_slicing():
    rng = np.random.default_rng(11)
    L, R = 50, 200
    x = rng.normal(size=L)
    y = rng.normal(size=R)
    mx = np.ones(L, dtype=bool)
    my = np.ones(R, dtype=bool)
    full = masked_ncc(x, mx, y, my, min_overlap=1, min_valid_fraction=0.0)
    part = masked_ncc(
        x, mx, y, my, min_overlap=1, min_valid_fraction=0.0, lag_range=(20, 40)
    )
    np.testing.assert_array_equal(part.lags, np.arange(20, 41))
    np.testing.assert_allclose(part.rho, full.rho[20:41], atol=0, rtol=0)
    np.testing.assert_array_equal(part.overlap, full.overlap[20:41])


def test_empty_lag_range_returns_empty():
    x = np.zeros(20)
    y = np.zeros(30)
    mx = np.ones(20, dtype=bool)
    my = np.ones(30, dtype=bool)
    r = masked_ncc(x, mx, y, my, min_overlap=1, min_valid_fraction=0.0, lag_range=(100, 200))
    assert r.lags.size == 0 and r.rho.size == 0


def test_invalid_shapes_raise():
    with pytest.raises(ValueError):
        masked_ncc(np.zeros(10), np.ones(9, bool), np.zeros(20), np.ones(20, bool),
                   min_overlap=1, min_valid_fraction=0.0)
    with pytest.raises(ValueError):
        masked_ncc(np.zeros(0), np.zeros(0, bool), np.zeros(0), np.zeros(0, bool),
                   min_overlap=1, min_valid_fraction=0.0)


def test_audio_longer_than_reference_raises():
    with pytest.raises(ValueError):
        masked_ncc(np.zeros(11), np.ones(11, bool), np.zeros(10), np.ones(10, bool),
                   min_overlap=1, min_valid_fraction=0.0)


def test_performance_target():
    """L=600, R=86400 in < 2 s (blueprint target)."""
    rng = np.random.default_rng(3)
    L, R = 600, 86_400
    x = rng.normal(size=L)
    y = rng.normal(size=R)
    mx = np.ones(L, dtype=bool)
    my = np.ones(R, dtype=bool)
    t0 = time.monotonic()
    masked_ncc(x, mx, y, my, min_overlap=60, min_valid_fraction=0.6)
    elapsed = time.monotonic() - t0
    assert elapsed < 2.0, f"masked_ncc took {elapsed:.2f}s (> 2s target)"
