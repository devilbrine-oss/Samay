"""Synthetic ENF grid-frequency traces via two-component OU with optional steps."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

import numpy as np
from scipy.signal import lfilter

from app.dsp.types import FrequencyTrace


@dataclass
class GridParams:
    nominal_hz: float = 50.0
    ou_std_hz: float = 0.020       # stationary std of fast OU component
    ou_tau_s: float = 120.0        # theta = 1/tau
    slow_std_hz: float = 0.015     # slow OU component
    slow_tau_s: float = 3600.0
    step_events: int = 0           # step changes per hour (Poisson rate)
    step_size_hz: float = 0.03
    mean_offset_hz: float = 0.0


def simulate_ou(n: int, dt_s: float, mu: float, theta: float, sigma: float,
                rng: np.random.Generator, x0: Optional[float] = None) -> np.ndarray:
    """Exact discrete OU transition.

    dX = theta*(mu - X) dt + sigma dW  with sigma = DIFFUSION coefficient.
    Stationary variance = sigma^2 / (2*theta).
    """
    if n < 0:
        raise ValueError("n must be >= 0")
    if n == 0:
        return np.empty(0, dtype=np.float64)
    if dt_s <= 0:
        raise ValueError("dt_s must be > 0")
    if theta <= 0:
        raise ValueError("theta must be > 0")
    if sigma < 0:
        raise ValueError("sigma must be >= 0")
    a = float(np.exp(-theta * dt_s))
    var_eps = (sigma ** 2) * (1.0 - a * a) / (2.0 * theta)
    std_eps = float(np.sqrt(var_eps))
    if x0 is None:
        x0 = float(rng.normal(mu, np.sqrt((sigma ** 2) / (2.0 * theta))))
    # y[t] = sum_{s=0..t} a^(t-s) * eps[s] via IIR filter
    eps = rng.normal(0.0, std_eps, size=n)
    y = lfilter([1.0], [1.0, -a], eps)
    decay = a ** np.arange(1, n + 1, dtype=np.float64)
    return mu + decay * (x0 - mu) + y


def make_grid_trace(duration_s: float, step_s: float = 1.0, *,
                    params: Optional[GridParams] = None,
                    seed: int = 0,
                    t0_utc: datetime) -> FrequencyTrace:
    """Return a fully-valid synthetic reference trace (data_kind='synthetic')."""
    if params is None:
        params = GridParams()
    if duration_s <= 0:
        raise ValueError("duration_s must be > 0")
    if step_s <= 0:
        raise ValueError("step_s must be > 0")
    if t0_utc is None or t0_utc.tzinfo is None:
        raise ValueError("t0_utc must be timezone-aware")
    n = int(round(duration_s / step_s))
    if n < 1:
        raise ValueError("duration too short for the requested step_s")

    ss = np.random.SeedSequence(int(seed))
    ss_fast, ss_slow, ss_step = ss.spawn(3)

    theta_fast = 1.0 / float(params.ou_tau_s)
    sigma_fast = float(params.ou_std_hz) * np.sqrt(2.0 * theta_fast)
    fast = simulate_ou(n, step_s, 0.0, theta_fast, sigma_fast,
                       np.random.default_rng(ss_fast))

    theta_slow = 1.0 / float(params.slow_tau_s)
    sigma_slow = float(params.slow_std_hz) * np.sqrt(2.0 * theta_slow)
    slow = simulate_ou(n, step_s, 0.0, theta_slow, sigma_slow,
                       np.random.default_rng(ss_slow))

    freq = float(params.nominal_hz) + float(params.mean_offset_hz) + fast + slow

    if params.step_events > 0:
        rng_step = np.random.default_rng(ss_step)
        duration_hours = duration_s / 3600.0
        expected = params.step_events * duration_hours
        n_events = int(rng_step.poisson(expected)) if expected > 0 else 0
        if n_events > 0:
            positions = np.sort(rng_step.integers(0, n, size=n_events))
            signs = rng_step.choice([-1.0, 1.0], size=n_events)
            steps = np.zeros(n, dtype=np.float64)
            for pos, sign in zip(positions, signs):
                steps[int(pos):] += float(sign) * float(params.step_size_hz)
            freq = freq + steps

    t_s = np.arange(n, dtype=np.float64) * float(step_s)
    return FrequencyTrace(
        kind="reference",
        t_s=t_s,
        freq_hz=freq,
        sigma_hz=np.full(n, np.nan),
        quality=np.ones(n),
        valid=np.ones(n, dtype=bool),
        step_s=float(step_s),
        t0_utc=t0_utc,
        data_kind="synthetic",
        meta={"seed": int(seed)},
    )
