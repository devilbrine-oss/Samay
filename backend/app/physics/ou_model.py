"""Ornstein-Uhlenbeck baseline simulation & diagnostic model (post-MVP).

**OU is a baseline simulation / diagnostic model, not a physical model of the
grid.**  The empirical null distribution (B4-D ``significance.py``) remains
the significance basis; this module exists so synthetic generators and reports
can quote "OU-consistent" properties.

Fitting uses the **exact discrete-time AR(1) form**::

    x_{t+dt} = c + φ · x_t + ε,    φ = exp(-θ·dt),    c = μ(1 - φ),
    Var(ε) = σ² · (1 - φ²) / (2θ)

Parameters ``(μ, θ, σ)`` are recovered from ``(c_hat, φ_hat, Var(ε)_hat)``.
Only pairs ``(t, t+1)`` with **both** samples valid contribute; gaps break the
chain and are never bridged.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np

try:  # re-export from B1; do not duplicate
    from app.synthetic.grid import simulate_ou  # noqa: F401
except Exception:  # pragma: no cover - only when B1 is absent
    def simulate_ou(*args, **kwargs):  # type: ignore[no-redef]
        raise ImportError(
            "simulate_ou is provided by app.synthetic.grid (Batch B1); "
            "import B1's synthetic package to use this re-export."
        )


@dataclass
class OUFit:
    mu: float
    theta: float
    sigma: float
    stationary_std: float
    dt_s: float
    n_used: int
    loglik: float
    mu_se: Optional[float] = None
    theta_se: Optional[float] = None
    sigma_se: Optional[float] = None
    diagnostics: dict = field(default_factory=dict)


# --------------------------------------------------------------------------- helpers


def stationary_variance(theta: float, sigma: float) -> float:
    """Stationary variance σ²/(2θ)."""
    if theta <= 0:
        raise ValueError("stationary_variance: theta must be > 0")
    return float(sigma ** 2 / (2.0 * theta))


def autocorrelation(theta: float, tau_s: np.ndarray) -> np.ndarray:
    """OU autocorrelation exp(-θ·|τ|)."""
    tau = np.asarray(tau_s, dtype=np.float64)
    return np.exp(-float(theta) * np.abs(tau))


def _lag1_autocorr(x: np.ndarray) -> Optional[float]:
    x = np.asarray(x, dtype=np.float64)
    if x.size < 2:
        return None
    v0 = float(x[:-1].std())
    v1 = float(x[1:].std())
    if v0 == 0.0 or v1 == 0.0:
        return None
    return float(np.corrcoef(x[:-1], x[1:])[0, 1])


def _diagnostics(x_t: np.ndarray, resid: np.ndarray, var_eps: float) -> dict:
    diag: dict = {}
    resid_std = resid / float(np.sqrt(var_eps)) if var_eps > 0 else resid

    ac1 = _lag1_autocorr(resid_std)
    diag["residual_lag1_autocorr"] = ac1

    # KS test on standardised residuals (against N(0,1))
    try:
        from scipy.stats import kstest
        diag["ks_p"] = float(kstest(resid_std, "norm").pvalue)
    except Exception:  # pragma: no cover
        diag["ks_p"] = None

    # Ljung-Box on standardised residuals
    try:
        from statsmodels.stats.diagnostic import acorr_ljungbox
        n = resid_std.size
        lag = max(1, min(10, n // 5))
        lb = acorr_ljungbox(resid_std, lags=[lag], return_df=True)
        diag["ljung_box_p"] = float(lb["lb_pvalue"].iloc[0])
    except Exception:  # pragma: no cover
        diag["ljung_box_p"] = None

    # Nonstationarity flag: t-test on a mean shift between first and second half
    diag["nonstationary_flag"] = False
    if x_t.size >= 20:
        half = x_t.size // 2
        try:
            from scipy.stats import ttest_ind
            _, p = ttest_ind(x_t[:half], x_t[half:], equal_var=False)
            if p is not None and p < 0.001:
                diag["nonstationary_flag"] = True
                diag["mean_shift_p"] = float(p)
        except Exception:  # pragma: no cover
            pass
    return diag


# Unit-root tolerance: |1 - phi| below this is float-level equality, not mean reversion.
_PHI_UNIT_ROOT_EPS = 1e-6


# --------------------------------------------------------------------------- fit


def fit_ou(x: np.ndarray, dt_s: float, valid: Optional[np.ndarray] = None) -> OUFit:
    """Exact discrete-time ML fit of an OU process via the AR(1) form.

    Parameters
    ----------
    x : np.ndarray
        Time series (Hz for ENF traces, but any units).
    dt_s : float
        Sampling interval (s).
    valid : np.ndarray (bool) or None
        Optional validity mask; only consecutive pairs where BOTH are valid
        contribute.

    Raises
    ------
    ValueError
        If too little data, or the implied φ is not in (0, 1) — the series is
        not mean-reverting / insufficient data.
    """
    x = np.asarray(x, dtype=np.float64)
    if x.ndim != 1:
        raise ValueError("fit_ou: x must be 1-D")
    n = x.shape[0]
    if n < 4:
        raise ValueError("fit_ou: x too short (need >= 4 samples)")
    if dt_s <= 0:
        raise ValueError("fit_ou: dt_s must be > 0")

    if valid is None:
        v = np.isfinite(x)
    else:
        v = np.asarray(valid, dtype=bool) & np.isfinite(x)
        if v.shape != x.shape:
            raise ValueError("fit_ou: valid must match x")

    both = v[:-1] & v[1:]
    N = int(both.sum())
    if N < 4:
        raise ValueError("fit_ou: insufficient valid (t, t+1) pairs")

    x_t = x[:-1][both]
    x_tp1 = x[1:][both]

    # OLS: x_tp1 = c + φ·x_t + ε
    A = np.column_stack([np.ones(N, dtype=np.float64), x_t])
    try:
        coef, *_ = np.linalg.lstsq(A, x_tp1, rcond=None)
    except np.linalg.LinAlgError as exc:
        raise ValueError(f"fit_ou: least-squares failed ({exc})") from exc
    c_hat = float(coef[0])
    phi_hat = float(coef[1])

    # A unit root estimated from a finite sample lands at 1 - O(1e-16) (e.g. a pure
    # trend gives 0.9999999999999994), so "phi < 1" alone lets a non-reverting series
    # through. Reject anything within _PHI_UNIT_ROOT_EPS of 1 as well.
    if not (0.0 < phi_hat <= 1.0 - _PHI_UNIT_ROOT_EPS):
        raise ValueError(
            f"fit_ou: not mean-reverting / insufficient data (φ_hat={phi_hat:.10f}, "
            f"need 0 < φ <= 1 - {_PHI_UNIT_ROOT_EPS:g})"
        )

    resid = x_tp1 - (c_hat + phi_hat * x_t)
    var_eps_ml = float(np.mean(resid ** 2))
    if var_eps_ml <= 0.0:
        raise ValueError("fit_ou: degenerate residual variance (constant input?)")
    var_eps_ols = float(np.sum(resid ** 2) / (N - 2))

    theta = float(-np.log(phi_hat) / dt_s)
    mu = float(c_hat / (1.0 - phi_hat))
    sigma_sq = float(var_eps_ml * 2.0 * theta / (1.0 - phi_hat ** 2))
    sigma = float(np.sqrt(max(sigma_sq, 0.0)))
    stat_var = stationary_variance(theta=theta, sigma=sigma)
    stat_std = float(np.sqrt(stat_var))

    # --- approximate standard errors via OLS + delta method -------------------
    mu_se: Optional[float] = None
    theta_se: Optional[float] = None
    sigma_se: Optional[float] = None
    try:
        AtA = A.T @ A
        cov_coef = var_eps_ols * np.linalg.inv(AtA)
        se_c = float(np.sqrt(cov_coef[0, 0]))
        se_phi = float(np.sqrt(cov_coef[1, 1]))
        cov_cphi = float(cov_coef[0, 1])

        # mu = c / (1 - φ):  delta method with covariance
        mu_se_sq = (
            (1.0 / (1.0 - phi_hat)) ** 2 * cov_coef[0, 0]
            + (c_hat / (1.0 - phi_hat) ** 2) ** 2 * cov_coef[1, 1]
            + 2.0 * (1.0 / (1.0 - phi_hat)) * (c_hat / (1.0 - phi_hat) ** 2) * cov_cphi
        )
        mu_se = float(np.sqrt(max(mu_se_sq, 0.0)))

        # theta = -log(φ)/dt
        d_theta_d_phi = -1.0 / (phi_hat * dt_s)
        theta_se = float(abs(d_theta_d_phi) * se_phi)

        # sigma² = var_eps · 2θ / (1 - φ²):  delta method in φ only
        d_sigma_sq_d_phi = var_eps_ml * 2.0 * (
            d_theta_d_phi / (1.0 - phi_hat ** 2)
            + theta * (-2.0 * phi_hat) / (1.0 - phi_hat ** 2) ** 2
        )
        if sigma > 0:
            d_sigma_d_phi = d_sigma_sq_d_phi / (2.0 * sigma)
            sigma_se = float(abs(d_sigma_d_phi) * se_phi)
    except np.linalg.LinAlgError:  # pragma: no cover
        mu_se = theta_se = sigma_se = None

    # log-likelihood of AR(1) transitions
    loglik = float(
        -0.5
        * (
            N * np.log(2.0 * np.pi * var_eps_ml)
            + float(np.sum(resid ** 2)) / var_eps_ml
        )
    )

    diag = _diagnostics(x_t=x_t, resid=resid, var_eps=var_eps_ml)

    return OUFit(
        mu=mu,
        theta=theta,
        sigma=sigma,
        stationary_std=stat_std,
        dt_s=float(dt_s),
        n_used=N,
        loglik=loglik,
        mu_se=mu_se,
        theta_se=theta_se,
        sigma_se=sigma_se,
        diagnostics=diag,
    )


# --------------------------------------------------------------------------- empirical comparison


def compare_to_empirical(
    x: np.ndarray, dt_s: float, fit: OUFit, max_lag_s: float
) -> dict:
    """Compare empirical ACF / Welch PSD of ``x`` to the OU model's predictions.

    Returns a dict with:
      ``acf_lags_s``, ``acf_empirical``, ``acf_model``,
      ``max_abs_acf_error`` (max |emp - model| over the lag grid),
      ``psd_summary`` (freqs and psd from Welch), or ``None`` if PSD fails.
    """
    x = np.asarray(x, dtype=np.float64)
    if x.ndim != 1:
        raise ValueError("compare_to_empirical: x must be 1-D")
    valid = np.isfinite(x)
    if dt_s <= 0:
        raise ValueError("compare_to_empirical: dt_s must be > 0")

    max_lag_samples = max(0, int(max_lag_s / dt_s))
    acf_lags: list[float] = []
    acf_emp: list[float] = []
    acf_model: list[float] = []

    for lag in range(max_lag_samples + 1):
        if lag == 0:
            pairs = valid
            x0 = x[pairs]
            x1 = x[pairs]
        else:
            pairs = valid[:-lag] & valid[lag:]
            x0 = x[:-lag][pairs]
            x1 = x[lag:][pairs]
        if x0.size < 10 or x0.std() == 0.0 or x1.std() == 0.0:
            continue
        r_emp = float(np.corrcoef(x0, x1)[0, 1])
        acf_lags.append(float(lag) * dt_s)
        acf_emp.append(r_emp)
        acf_model.append(float(np.exp(-fit.theta * lag * dt_s)))

    max_err: Optional[float] = None
    if acf_emp:
        max_err = float(np.nanmax(np.abs(np.array(acf_emp) - np.array(acf_model))))

    psd_summary: Optional[dict] = None
    try:
        from scipy.signal import welch

        good = x[valid]
        if good.size >= 16:
            nperseg = min(256, good.size)
            f, psd = welch(good, fs=1.0 / float(dt_s), nperseg=nperseg)
            psd_summary = {"freqs_hz": f.tolist(), "psd": psd.tolist()}
    except Exception:  # pragma: no cover
        psd_summary = None

    return {
        "acf_lags_s": acf_lags,
        "acf_empirical": acf_emp,
        "acf_model": acf_model,
        "max_abs_acf_error": max_err,
        "psd_summary": psd_summary,
    }
