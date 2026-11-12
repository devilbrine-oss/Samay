"""B2-Q tests for app/physics/grid_model.py. Deterministic; no I/O."""
from __future__ import annotations

import logging

import numpy as np
import pytest

from app.physics import grid_model as gm
from app.physics.units import wrap_phase


def test_harmonic_roundtrip():
    f0 = 50.03
    for k in (1, 2, 3, 4):
        assert gm.normalize_harmonic(gm.harmonic_frequency(f0, k), k) == pytest.approx(f0, abs=1e-12)
    assert gm.harmonic_frequency(50.0, 2) == 100.0
    arr = np.array([49.99, 50.01])
    np.testing.assert_allclose(gm.harmonic_frequency(arr, 3), 3 * arr)
    np.testing.assert_allclose(gm.normalize_harmonic(3 * arr, 3), arr)


@pytest.mark.parametrize("k", [0, -1, 2.5, "2", None, True])
def test_bad_harmonic_raises(k):
    with pytest.raises(ValueError):
        gm.harmonic_frequency(50.0, k)
    with pytest.raises(ValueError):
        gm.normalize_harmonic(100.0, k)


def test_instantaneous_frequency_recovers_ramp_and_wraps():
    dt, n = 0.001, 2001
    t = np.arange(n) * dt
    phase = 2 * np.pi * 50.1 * t
    f = gm.instantaneous_frequency_from_phase(phase, dt)
    assert f.shape == (n,)
    # linear ramp: gradient is exact up to fp rounding (~1e-11 Hz here)
    np.testing.assert_allclose(f, 50.1, atol=1e-9)
    wrapped = wrap_phase(phase)
    f2 = gm.instantaneous_frequency_from_phase(wrapped, dt, unwrap=True)
    np.testing.assert_allclose(f2, 50.1, atol=1e-9)


def test_instantaneous_frequency_edge_cases():
    assert gm.instantaneous_frequency_from_phase(np.empty(0), 0.001).shape == (0,)
    out = gm.instantaneous_frequency_from_phase(np.array([1.0]), 0.001)
    assert out.shape == (1,) and np.isnan(out[0])
    with pytest.raises(ValueError):
        gm.instantaneous_frequency_from_phase(np.zeros(10), 0.0)
    with pytest.raises(ValueError):
        gm.instantaneous_frequency_from_phase(np.zeros((2, 2)), 0.001)


def test_rocof_linear_and_constant():
    dt = 0.1
    t = np.arange(101) * dt
    f = 50.0 + 0.01 * t
    np.testing.assert_allclose(gm.rocof(f, dt), 0.01, atol=1e-12)
    np.testing.assert_allclose(gm.rocof(np.full(50, 50.0), 1.0), 0.0, atol=1e-15)
    assert np.isnan(gm.rocof(np.array([50.0]), 1.0)[0])
    assert gm.rocof(np.empty(0), 1.0).shape == (0,)


def test_swing_step_matches_manual_euler():
    # df_next = 0 + dt*(f0/(2H))*(dP_net - D*0) = 0.001*5*0.1 = 5e-4 Hz
    nxt = gm.swing_equation_step(0.0, 0.1, 0.0, H_s=5.0, D=1.0, f0_hz=50.0, dt_s=0.001)
    assert nxt == pytest.approx(5e-4, rel=1e-12)
    assert isinstance(nxt, float)


def test_simulate_swing_constant_step_closed_form():
    # tau = (2H/f0)/D = 0.2 s; df_inf = dP/D = 0.1 Hz.
    # dt/tau = 0.005 -> worst-case Euler vs closed-form relative error ~0.25%
    # (first sample), well inside the required 1%.
    H, D, f0, dt = 5.0, 1.0, 50.0, 0.001
    n, dP = 1000, 0.1
    sim = gm.simulate_swing(np.full(n, dP), H_s=H, D=D, f0_hz=f0, dt_s=dt)
    assert sim.shape == (n,)
    tau = (2 * H / f0) / D
    t = (np.arange(n) + 1) * dt  # out[i] is state at t=(i+1)*dt
    closed = (dP / D) * (1.0 - np.exp(-t / tau))
    np.testing.assert_allclose(sim, closed, rtol=0.01, atol=1e-12)
    assert sim[-1] == pytest.approx(dP / D, rel=0.01)


def test_simulate_swing_stability_warning(caplog):
    # tau = (2*1/50)/1 = 0.04 s; dt = 0.05 s violates dt < tau
    with caplog.at_level(logging.WARNING, logger="app.physics.grid_model"):
        gm.simulate_swing(np.full(10, 0.1), H_s=1.0, D=1.0, dt_s=0.05)
    assert any("stability" in r.getMessage().lower() for r in caplog.records)


def test_simulate_swing_no_warning_when_stable(caplog):
    with caplog.at_level(logging.WARNING, logger="app.physics.grid_model"):
        gm.simulate_swing(np.full(10, 0.1), H_s=5.0, D=1.0, dt_s=0.001)
        gm.simulate_swing(np.full(10, 0.1), H_s=5.0, D=0.0, dt_s=1.0)  # D=0: no bound
    assert not caplog.records


def test_simulate_swing_validation_and_edges():
    with pytest.raises(ValueError):
        gm.simulate_swing(np.zeros(3), H_s=0.0, D=1.0, dt_s=0.01)
    with pytest.raises(ValueError):
        gm.simulate_swing(np.zeros(3), H_s=5.0, D=1.0, dt_s=0.0)
    with pytest.raises(ValueError):
        gm.simulate_swing(np.zeros(3), H_s=5.0, D=-1.0, dt_s=0.01)
    with pytest.raises(ValueError):
        gm.simulate_swing(np.zeros((2, 2)), H_s=5.0, D=1.0, dt_s=0.01)
    assert gm.simulate_swing(np.empty(0), H_s=5.0, D=1.0, dt_s=0.01).shape == (0,)
    # pure integrator with zero forcing: state holds at the initial condition
    out = gm.simulate_swing(np.zeros(5), H_s=5.0, D=0.0, dt_s=0.01, delta_f0_hz=0.05)
    np.testing.assert_allclose(out, 0.05, atol=1e-15)


def test_nominal_period_ms():
    assert gm.nominal_period_ms() == 20.0
    assert gm.nominal_period_ms(60.0) == pytest.approx(1000.0 / 60.0)
    with pytest.raises(ValueError):
        gm.nominal_period_ms(0.0)
