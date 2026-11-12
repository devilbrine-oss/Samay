"""B2-Q tests for app/physics/units.py. Deterministic; no I/O."""
from __future__ import annotations

import numpy as np
import pytest

from app.physics import units


def test_hz_mhz_roundtrip_scalar_and_array():
    assert units.hz_to_mhz(0.02) == pytest.approx(20.0)
    assert isinstance(units.hz_to_mhz(0.02), float)
    arr = np.array([0.0, 0.02, -0.05])
    out = units.hz_to_mhz(arr)
    assert isinstance(out, np.ndarray)
    np.testing.assert_allclose(out, [0.0, 20.0, -50.0])
    np.testing.assert_allclose(units.mhz_to_hz(out), arr)


def test_50hz_period_and_angular():
    # T = 1/50 = 0.02 s exactly; omega = 2*pi*50 ≈ 314.159265 rad/s
    assert units.period_s(50.0) == pytest.approx(0.02, abs=1e-15)
    assert units.angular_frequency(50.0) == pytest.approx(314.159265, abs=1e-6)


def test_period_nonpositive_raises():
    for bad in (0.0, -1.0, -np.inf):
        with pytest.raises(ValueError):
            units.period_s(bad)
    with pytest.raises(ValueError):
        units.period_s(np.array([50.0, 0.0, 60.0]))


def test_period_nan_and_inf_passthrough():
    assert np.isnan(units.period_s(float("nan")))
    assert units.period_s(np.inf) == 0.0  # documented choice
    out = units.period_s(np.array([50.0, np.nan]))
    np.testing.assert_allclose(out, [0.02, np.nan], equal_nan=True)


def test_deviation():
    assert units.deviation_hz(50.02) == pytest.approx(0.02, abs=1e-12)
    assert units.deviation_mhz(50.02) == pytest.approx(20.0, abs=1e-9)
    assert units.deviation_hz(60.0, nominal=60.0) == 0.0
    np.testing.assert_allclose(units.deviation_mhz(np.array([49.99, 50.01])), [-10.0, 10.0], atol=1e-9)


def test_ppm_roundtrip():
    # 20 mHz at 50 Hz = 400 ppm = 4e-4 relative ratio
    assert units.ppm_to_ratio(400.0) == pytest.approx(4e-4)
    assert units.ratio_to_ppm(4e-4) == pytest.approx(400.0)
    a = np.array([-100.0, 0.0, 250.0])
    np.testing.assert_allclose(units.ratio_to_ppm(units.ppm_to_ratio(a)), a)


def test_db_semantics():
    assert units.db10(100.0) == pytest.approx(20.0)
    assert units.db20(10.0) == pytest.approx(20.0)
    assert units.db10(1.0) == 0.0
    assert units.db20(1.0) == 0.0
    assert units.db10(0.0) == -np.inf
    assert np.isnan(units.db10(-1.0))
    assert np.isnan(units.db20(-2.0))
    assert np.isnan(units.db10(float("nan")))


def test_wrap_phase_principal_interval():
    assert units.wrap_phase(np.pi) == pytest.approx(np.pi)
    assert units.wrap_phase(-np.pi) == pytest.approx(np.pi)  # (-pi, pi]: -pi -> +pi
    assert units.wrap_phase(3 * np.pi) == pytest.approx(np.pi)
    assert units.wrap_phase(2 * np.pi) == pytest.approx(0.0, abs=1e-12)
    assert units.wrap_phase(-np.pi / 2) == pytest.approx(-np.pi / 2)
    rng = np.random.default_rng(7)
    x = rng.uniform(-100.0, 100.0, 1000)
    w = units.wrap_phase(x)
    assert np.all(w > -np.pi) and np.all(w <= np.pi + 1e-12)
    # equivalence modulo 2*pi (cos is 2pi-periodic); fp mod error << 1e-9 here
    np.testing.assert_allclose(np.cos(w), np.cos(x), atol=1e-9)
    assert np.isnan(units.wrap_phase(float("nan")))


def test_scalar_kind_preserved_for_all_functions():
    fns = (
        units.hz_to_mhz, units.mhz_to_hz, units.angular_frequency,
        units.ppm_to_ratio, units.ratio_to_ppm, units.db10, units.db20,
        units.wrap_phase, units.period_s,
    )
    for fn in fns:
        assert isinstance(fn(1.0), float)
        assert isinstance(fn(np.array([1.0])), np.ndarray)


def test_empty_arrays():
    e = np.empty(0)
    assert units.hz_to_mhz(e).shape == (0,)
    assert units.period_s(e).shape == (0,)
    assert units.wrap_phase(e).shape == (0,)
    assert units.db10(e).shape == (0,)
