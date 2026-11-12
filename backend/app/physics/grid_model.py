"""SAMAY grid model — simplified aggregate model for illustration/sensitivity experiments, not a grid simulator.

Batch B2-Q. Pure functions, no I/O, no global state.

Swing equation (aggregate, one area):
    (2*H / f0) * d(df)/dt = dP_gen - dP_load - D * df
Units, exactly:
    df      Hz        frequency deviation from nominal (NOT per-unit,
                      despite the legacy parameter name ``delta_f_pu``)
    dP_*    pu        power imbalance on a common MVA base
    H       s         inertia constant
    D       pu/Hz     damping coefficient
    f0      Hz        nominal frequency
    dt      s         time step
Derived: time constant tau = (2*H/f0)/D seconds; steady state df_inf = dP_net/D Hz.
Explicit Euler is stable only for dt < tau (when D > 0); simulate_swing logs a
warning when the bound is violated. D == 0 is a pure integrator (no bound).

Derivative helpers use np.gradient (edge_order=1): central differences in the
interior, one-sided first-order differences at the two end points. Inputs with
fewer than 2 samples return all-NaN (derivative undefined). NaNs propagate to
adjacent samples; nothing is interpolated.
"""
from __future__ import annotations

import logging

import numpy as np

logger = logging.getLogger(__name__)

__all__ = [
    "harmonic_frequency", "normalize_harmonic",
    "instantaneous_frequency_from_phase", "rocof",
    "swing_equation_step", "simulate_swing", "nominal_period_ms",
]

_TWO_PI = 2.0 * np.pi


def _validate_harmonic(k: object) -> int:
    """k must be an integer >= 1 (integral floats like 2.0 accepted; bool rejected)."""
    if isinstance(k, bool):
        raise ValueError(f"harmonic k must be an integer >= 1, got {k!r}")
    if isinstance(k, (int, np.integer)):
        ki = int(k)
    elif isinstance(k, (float, np.floating)) and np.isfinite(k) and float(k).is_integer():
        ki = int(k)
    else:
        raise ValueError(f"harmonic k must be an integer >= 1, got {k!r}")
    if ki < 1:
        raise ValueError(f"harmonic k must be >= 1, got {ki}")
    return ki


def harmonic_frequency(f0_hz: float | np.ndarray, k: int) -> float | np.ndarray:
    """Fundamental-equivalent f0 (Hz) -> harmonic frequency k*f0 (Hz).

    k must be an integer >= 1 else ValueError. Scalar in -> float out.
    """
    ki = _validate_harmonic(k)
    a = np.asarray(f0_hz, dtype=np.float64)
    out = a * ki
    return float(out) if out.ndim == 0 else out


def normalize_harmonic(f_k_hz: float | np.ndarray, k: int) -> float | np.ndarray:
    """Harmonic frequency f_k (Hz) -> fundamental-equivalent f_k/k (Hz).

    k must be an integer >= 1 else ValueError. This normalisation is mandatory
    before any comparison or fusion (CONTRACT §1).
    """
    ki = _validate_harmonic(k)
    a = np.asarray(f_k_hz, dtype=np.float64)
    out = a / ki
    return float(out) if out.ndim == 0 else out


def _validate_dt(dt_s: float) -> float:
    dt = float(dt_s)
    if not np.isfinite(dt) or dt <= 0:
        raise ValueError(f"dt_s must be a finite number > 0 s, got {dt_s!r}")
    return dt


def instantaneous_frequency_from_phase(
    phase_rad: np.ndarray, dt_s: float, *, unwrap: bool = True
) -> np.ndarray:
    """Instantaneous frequency f = (1/2pi) * dphi/dt, in Hz, from phase samples.

    phase_rad: 1-D array of phase samples (rad), uniform spacing dt_s (s).
    unwrap=True applies np.unwrap first (handles 2pi wraps). Derivative via
    np.gradient: central in the interior, one-sided first-order at the ends.
    Returns float64 array of the SAME length. n == 0 -> empty; n == 1 -> [NaN].
    NaNs propagate (no interpolation). Raises ValueError for non-1-D input or
    dt_s <= 0.
    """
    dt = _validate_dt(dt_s)
    ph = np.asarray(phase_rad, dtype=np.float64)
    if ph.ndim != 1:
        raise ValueError(f"phase_rad must be 1-D, got shape {ph.shape}")
    n = ph.size
    if n == 0:
        return np.empty(0, dtype=np.float64)
    if n == 1:
        return np.array([np.nan], dtype=np.float64)
    if unwrap:
        ph = np.unwrap(ph)
    return np.gradient(ph, dt) / _TWO_PI


def rocof(freq_hz: np.ndarray, dt_s: float) -> np.ndarray:
    """Rate of change of frequency, Hz/s, via central differences (np.gradient).

    End points use one-sided first-order differences. Same length as input.
    n == 0 -> empty; n == 1 -> [NaN]. NaNs propagate to adjacent samples.
    """
    dt = _validate_dt(dt_s)
    f = np.asarray(freq_hz, dtype=np.float64)
    if f.ndim != 1:
        raise ValueError(f"freq_hz must be 1-D, got shape {f.shape}")
    n = f.size
    if n == 0:
        return np.empty(0, dtype=np.float64)
    if n == 1:
        return np.array([np.nan], dtype=np.float64)
    return np.gradient(f, dt)


def _validate_swing(H_s: float, D: float, f0_hz: float, dt_s: float) -> tuple[float, float, float, float]:
    H = float(H_s)
    Dv = float(D)
    f0 = float(f0_hz)
    dt = float(dt_s)
    if not np.isfinite(H) or H <= 0:
        raise ValueError(f"H_s must be > 0 s, got {H_s!r}")
    if not np.isfinite(dt) or dt <= 0:
        raise ValueError(f"dt_s must be > 0 s, got {dt_s!r}")
    if not np.isfinite(f0) or f0 <= 0:
        raise ValueError(f"f0_hz must be > 0 Hz, got {f0_hz!r}")
    if not np.isfinite(Dv) or Dv < 0:
        raise ValueError(f"D must be >= 0 pu/Hz, got {D!r}")
    return H, Dv, f0, dt


def swing_equation_step(
    delta_f_pu: float | np.ndarray,
    dP_gen_pu: float | np.ndarray,
    dP_load_pu: float | np.ndarray,
    *,
    H_s: float,
    D: float,
    f0_hz: float = 50.0,
    dt_s: float,
) -> float | np.ndarray:
    """One explicit-Euler step of the aggregate swing equation; returns next df.

    UNITS (exact): ``delta_f_pu`` is df in **Hz** (the parameter name is kept
    for contract compatibility but the value is NOT per-unit); dP_gen_pu and
    dP_load_pu are per-unit on a common base; D is pu/Hz; H_s seconds; f0_hz Hz;
    dt_s seconds. Update:
        df_next = df + dt * (f0 / (2H)) * (dP_gen - dP_load - D*df)
    Accepts scalars or broadcastable arrays; scalar in -> float out.
    Validates H_s > 0, dt_s > 0, f0_hz > 0, D >= 0 (ValueError otherwise).
    """
    H, Dv, f0, dt = _validate_swing(H_s, D, f0_hz, dt_s)
    df = np.asarray(delta_f_pu, dtype=np.float64)
    pg = np.asarray(dP_gen_pu, dtype=np.float64)
    pl = np.asarray(dP_load_pu, dtype=np.float64)
    out = df + dt * (f0 / (2.0 * H)) * (pg - pl - Dv * df)
    return float(out) if out.ndim == 0 else out


def simulate_swing(
    dP_net_pu: np.ndarray,
    *,
    H_s: float,
    D: float,
    f0_hz: float = 50.0,
    dt_s: float,
    delta_f0_hz: float = 0.0,
) -> np.ndarray:
    """Simulate df (Hz) under a net power imbalance series via explicit Euler.

    dP_net_pu: 1-D array, per-unit net imbalance (gen - load) on a common base;
    sample i is held constant over interval [i*dt, (i+1)*dt).
    Returns float64 array of length n: out[i] is the state at t = (i+1)*dt,
    i.e. after i+1 Euler steps starting from delta_f0_hz (state at t=0, not
    included in the output). Empty input -> empty array.

    Validates H_s > 0, dt_s > 0, f0_hz > 0, D >= 0. Logs a WARNING (logger
    ``app.physics.grid_model``) when D > 0 and dt_s >= (2H/f0)/D, the
    explicit-Euler stability bound. D == 0: pure integrator, no bound.
    Non-finite input samples propagate (no interpolation). Complexity O(n).
    """
    H, Dv, f0, dt = _validate_swing(H_s, D, f0_hz, dt_s)
    u = np.asarray(dP_net_pu, dtype=np.float64)
    if u.ndim != 1:
        raise ValueError(f"dP_net_pu must be 1-D, got shape {u.shape}")
    x = float(delta_f0_hz)
    if not np.isfinite(x):
        raise ValueError(f"delta_f0_hz must be finite, got {delta_f0_hz!r}")
    if Dv > 0:
        tau = (2.0 * H / f0) / Dv
        if dt >= tau:
            logger.warning(
                "explicit-Euler stability bound violated: dt_s=%g s >= (2H/f0)/D = %g s; "
                "simulate_swing results may be unstable",
                dt, tau,
            )
    gain = dt * (f0 / (2.0 * H))
    a = 1.0 - gain * Dv
    out = np.empty(u.size, dtype=np.float64)
    for i in range(u.size):  # loop over time steps (not samples) — O(n)
        x = a * x + gain * u[i]
        out[i] = x
    return out


def nominal_period_ms(f0: float = 50.0) -> float:
    """Nominal period in milliseconds: 1000/f0 (50 Hz -> 20.0 ms).

    Raises ValueError for non-finite or non-positive f0.
    """
    f = float(f0)
    if not np.isfinite(f) or f <= 0:
        raise ValueError(f"f0 must be > 0 Hz, got {f0!r}")
    return 1000.0 / f
