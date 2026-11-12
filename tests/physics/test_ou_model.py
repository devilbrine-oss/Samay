"""Tests for app.physics.ou_model."""
from __future__ import annotations

import numpy as np
import pytest

from app.physics.ou_model import (
    OUFit,
    autocorrelation,
    compare_to_empirical,
    fit_ou,
    stationary_variance,
)


def _simulate_ou(rng, n, dt, mu, theta, sigma):
    phi = float(np.exp(-theta * dt))
    sd_eps = float(sigma * np.sqrt((1.0 - phi ** 2) / (2.0 * theta)))
    x = np.empty(n)
    x[0] = mu + rng.normal(0.0, sigma / np.sqrt(2 * theta))
    for i in range(1, n):
        x[i] = mu * (1.0 - phi) + phi * x[i - 1] + rng.normal(0.0, sd_eps)
    return x


def test_recover_params_se_consistent():
    """Recover (mu, theta, sigma); tolerances reflect the effective sample size."""
    rng = np.random.default_rng(0)
    mu, theta, sigma = 50.0, 0.02, 0.001
    dt = 1.0
    n = 50_000
    x = _simulate_ou(rng, n, dt, mu, theta, sigma)
    fit = fit_ou(x, dt)
    assert isinstance(fit, OUFit)
    assert abs(fit.mu - mu) / mu < 0.01
    if fit.theta_se is not None:
        assert abs(fit.theta - theta) <= 3 * fit.theta_se, (fit.theta, fit.theta_se)
    if fit.sigma_se is not None:
        assert abs(fit.sigma - sigma) <= 3 * fit.sigma_se, (fit.sigma, fit.sigma_se)


def test_recover_params_relative_error():
    """For N=50k the relative errors are typically a few percent."""
    rng = np.random.default_rng(1)
    mu, theta, sigma = 50.0, 0.05, 0.002
    x = _simulate_ou(rng, 50_000, 1.0, mu, theta, sigma)
    fit = fit_ou(x, 1.0)
    assert abs(fit.theta - theta) / theta < 0.10
    assert abs(fit.sigma - sigma) / sigma < 0.10


def test_handles_gaps():
    rng = np.random.default_rng(2)
    x = _simulate_ou(rng, 5000, 1.0, 50.0, 0.05, 0.002)
    x[2000:2100] = np.nan
    fit = fit_ou(x, 1.0)
    # Gap is 100 samples out of 5000, so n_used is at most 4900
    assert fit.n_used > 4000
    assert fit.n_used < 5000


def test_nonstationary_flag_on_trend():
    rng = np.random.default_rng(3)
    n = 5000
    x = np.linspace(50.0, 51.0, n) + rng.normal(0, 0.001, n)
    # Trend may push phi close to 1; accept either (fit raises or flag=True)
    try:
        fit = fit_ou(x, 1.0)
    except ValueError:
        return
    assert fit.diagnostics.get("nonstationary_flag") is True or fit.diagnostics.get(
        "mean_shift_p", 1.0
    ) < 0.1


def test_refuses_non_reverting():
    n = 500
    x = np.linspace(50.0, 51.0, n)  # pure trend, phi > 1
    with pytest.raises(ValueError):
        fit_ou(x, 1.0)


def test_too_short_raises():
    with pytest.raises(ValueError):
        fit_ou(np.array([50.0, 50.1]), 1.0)


def test_bad_dt_raises():
    with pytest.raises(ValueError):
        fit_ou(np.arange(10.0), 0.0)


def test_stationary_variance():
    theta, sigma = 0.02, 0.001
    v = stationary_variance(theta, sigma)
    assert v == pytest.approx(sigma ** 2 / (2 * theta))


def test_stationary_variance_bad_theta():
    with pytest.raises(ValueError):
        stationary_variance(0.0, 0.001)


def test_autocorrelation():
    theta = 0.02
    tau = np.array([0.0, 10.0, 50.0])
    acf = autocorrelation(theta, tau)
    np.testing.assert_allclose(acf, np.exp(-theta * tau), atol=1e-15)
    acf_neg = autocorrelation(theta, -tau)
    np.testing.assert_allclose(acf_neg, acf, atol=1e-15)


def test_compare_to_empirical_sane():
    rng = np.random.default_rng(4)
    mu, theta, sigma = 50.0, 0.05, 0.002
    x = _simulate_ou(rng, 20_000, 1.0, mu, theta, sigma)
    fit = fit_ou(x, 1.0)
    cmp = compare_to_empirical(x, 1.0, fit, max_lag_s=50.0)
    assert "max_abs_acf_error" in cmp
    assert cmp["max_abs_acf_error"] is not None
    # Model should be close to empirical ACF
    assert cmp["max_abs_acf_error"] < 0.15, cmp["max_abs_acf_error"]
    assert cmp["psd_summary"] is not None


def test_fit_returns_diagnostics_keys():
    rng = np.random.default_rng(5)
    x = _simulate_ou(rng, 5000, 1.0, 50.0, 0.05, 0.002)
    fit = fit_ou(x, 1.0)
    for k in ("residual_lag1_autocorr", "ks_p", "ljung_box_p", "nonstationary_flag"):
        assert k in fit.diagnostics
