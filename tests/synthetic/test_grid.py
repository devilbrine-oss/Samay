"""Tests for app.synthetic.grid."""
from __future__ import annotations

from datetime import timezone

import numpy as np
import pytest

from app.dsp.types import FrequencyTrace
from app.synthetic.grid import GridParams, make_grid_trace, simulate_ou


def test_stationary_variance():
    # theta=0.5 -> stationary std^2 = sigma^2/(2*theta) = sigma^2
    theta = 0.5
    sigma = 0.1
    rng = np.random.default_rng(0)
    x = simulate_ou(200_000, 1.0, 0.0, theta, sigma, rng)
    var_hat = float(np.var(x))
    var_theory = sigma ** 2 / (2.0 * theta)
    assert abs(var_hat - var_theory) / var_theory < 0.05, (var_hat, var_theory)


def test_lag1_autocorr():
    theta = 0.5
    sigma = 0.1
    rng = np.random.default_rng(1)
    x = simulate_ou(200_000, 1.0, 0.0, theta, sigma, rng)
    # lag-1 autocorr = exp(-theta*dt) = exp(-0.5)
    xc = x - x.mean()
    rho1 = float(np.sum(xc[1:] * xc[:-1]) / np.sum(xc * xc))
    assert abs(rho1 - np.exp(-theta * 1.0)) < 0.02, rho1


def test_determinism_same_seed():
    t0 = make_grid_trace(60.0, 1.0, seed=42,
                         t0_utc=__import__("datetime").datetime(2026, 11, 10, 10, 0, 0, tzinfo=timezone.utc))
    t1 = make_grid_trace(60.0, 1.0, seed=42,
                         t0_utc=__import__("datetime").datetime(2026, 11, 10, 10, 0, 0, tzinfo=timezone.utc))
    assert np.array_equal(t0.freq_hz, t1.freq_hz)


def test_different_seeds_differ():
    from datetime import datetime
    t0 = datetime(2026, 11, 10, 10, 0, 0, tzinfo=timezone.utc)
    a = make_grid_trace(60.0, 1.0, seed=1, t0_utc=t0)
    b = make_grid_trace(60.0, 1.0, seed=2, t0_utc=t0)
    assert not np.allclose(a.freq_hz, b.freq_hz)


def test_trace_invariants_and_labels():
    from datetime import datetime
    t0 = datetime(2026, 11, 10, 10, 0, 0, tzinfo=timezone.utc)
    tr = make_grid_trace(30.0, 1.0, params=GridParams(ou_std_hz=0.01, slow_std_hz=0.005),
                         seed=3, t0_utc=t0)
    assert isinstance(tr, FrequencyTrace)
    assert tr.kind == "reference"
    assert tr.data_kind == "synthetic"
    assert len(tr) == 30
    assert np.all(tr.valid)
    assert np.all(np.isfinite(tr.freq_hz))
    assert tr.t0_utc == t0
    assert tr.step_s == 1.0


def test_validation():
    from datetime import datetime
    t0 = datetime(2026, 11, 10, 10, 0, 0, tzinfo=timezone.utc)
    with pytest.raises(ValueError):
        make_grid_trace(0.0, t0_utc=t0)
    with pytest.raises(ValueError):
        make_grid_trace(-5.0, t0_utc=t0)
    with pytest.raises(ValueError):
        make_grid_trace(10.0, step_s=-1.0, t0_utc=t0)
    with pytest.raises(ValueError):
        make_grid_trace(10.0, t0_utc=datetime(2026, 1, 1))  # naive


def test_steps_increase_mean():
    # Steps push mean |freq deviation| up
    from datetime import datetime
    t0 = datetime(2026, 11, 10, 10, 0, 0, tzinfo=timezone.utc)
    no_steps = make_grid_trace(600.0, 1.0,
                               params=GridParams(ou_std_hz=0.0, slow_std_hz=0.0,
                                                 step_events=0),
                               seed=10, t0_utc=t0)
    with_steps = make_grid_trace(600.0, 1.0,
                                 params=GridParams(ou_std_hz=0.0, slow_std_hz=0.0,
                                                   step_events=10, step_size_hz=0.05),
                                 seed=10, t0_utc=t0)
    assert np.std(with_steps.freq_hz) > np.std(no_steps.freq_hz)
