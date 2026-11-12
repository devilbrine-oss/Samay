"""SAMAY unit-conversion helpers (CONTRACT v1.0, batch B2-Q).

Pure functions. Every function accepts a scalar (int/float/np scalar) or an
array-like and returns the same kind: scalar in -> Python float out,
ndarray in -> np.ndarray (float64) out. 0-d arrays are treated as scalars.
NaN passes through unchanged everywhere.

Conventions (documented choices, see batch spec):
* Hz is canonical internally; mHz is a display unit only.
* ppm is a *relative deviation*: ppm_to_ratio(ppm) = ppm * 1e-6, i.e. the
  dimensionless fraction df/f0 (NOT the multiplicative factor 1 + ppm*1e-6).
* period_s: raises ValueError if ANY element is <= 0 (zero, negative, -inf).
  NaN passes through; +inf maps to period 0.0 s. No array ever yields inf.
* db10/db20: ratio 0 -> -inf, negative ratio -> NaN (numpy log semantics).
* wrap_phase: principal value in (-pi, pi]; -pi maps to +pi.
"""
from __future__ import annotations

import numpy as np

__all__ = [
    "hz_to_mhz", "mhz_to_hz", "deviation_hz", "deviation_mhz",
    "period_s", "angular_frequency", "ppm_to_ratio", "ratio_to_ppm",
    "db10", "db20", "wrap_phase",
]

_TWO_PI = 2.0 * np.pi


def _asarray(x: float | np.ndarray) -> np.ndarray:
    return np.asarray(x, dtype=np.float64)


def _return_like(arr_in: np.ndarray, out: np.ndarray) -> float | np.ndarray:
    """Scalar (0-d) in -> Python float out; otherwise float64 ndarray."""
    out = np.asarray(out, dtype=np.float64)
    if arr_in.ndim == 0:
        return float(out)
    return out


def hz_to_mhz(x: float | np.ndarray) -> float | np.ndarray:
    """Hz -> millihertz (display unit). NaN passes through."""
    a = _asarray(x)
    return _return_like(a, a * 1000.0)


def mhz_to_hz(x: float | np.ndarray) -> float | np.ndarray:
    """millihertz -> Hz. NaN passes through."""
    a = _asarray(x)
    return _return_like(a, a / 1000.0)


def deviation_hz(f: float | np.ndarray, nominal: float = 50.0) -> float | np.ndarray:
    """Frequency deviation f - nominal, in Hz. NaN passes through."""
    a = _asarray(f)
    return _return_like(a, a - float(nominal))


def deviation_mhz(f: float | np.ndarray, nominal: float = 50.0) -> float | np.ndarray:
    """Frequency deviation (f - nominal) * 1000, in mHz (display only)."""
    a = _asarray(f)
    return _return_like(a, (a - float(nominal)) * 1000.0)


def period_s(f_hz: float | np.ndarray) -> float | np.ndarray:
    """Period T = 1/f in seconds.

    Raises ValueError if any element is <= 0 (including -inf): a non-positive
    frequency has no physical period and we refuse to emit inf silently.
    NaN passes through; +inf yields 0.0 s. Empty arrays return empty arrays.
    """
    a = _asarray(f_hz)
    bad = a <= 0  # NaN compares False -> passes through
    if np.any(bad):
        first = a[bad].ravel()[0]
        raise ValueError(f"period_s: frequency must be > 0 Hz, got {first!r}")
    with np.errstate(divide="ignore", invalid="ignore"):
        out = 1.0 / a
    return _return_like(a, out)


def angular_frequency(f_hz: float | np.ndarray) -> float | np.ndarray:
    """Angular frequency omega = 2*pi*f, in rad/s. NaN passes through."""
    a = _asarray(f_hz)
    return _return_like(a, _TWO_PI * a)


def ppm_to_ratio(ppm: float | np.ndarray) -> float | np.ndarray:
    """Parts-per-million relative deviation -> dimensionless ratio (ppm * 1e-6).

    The ratio is df/f0, NOT 1 + df/f0. NaN passes through.
    """
    a = _asarray(ppm)
    return _return_like(a, a * 1e-6)


def ratio_to_ppm(r: float | np.ndarray) -> float | np.ndarray:
    """Dimensionless relative ratio -> ppm (r * 1e6). Inverse of ppm_to_ratio."""
    a = _asarray(r)
    return _return_like(a, a * 1e6)


def db10(power_ratio: float | np.ndarray) -> float | np.ndarray:
    """10*log10(power_ratio), dB. 0 -> -inf; negative -> NaN; NaN passes through."""
    a = _asarray(power_ratio)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = 10.0 * np.log10(a)
    return _return_like(a, out)


def db20(amplitude_ratio: float | np.ndarray) -> float | np.ndarray:
    """20*log10(amplitude_ratio), dB. 0 -> -inf; negative -> NaN; NaN passes through."""
    a = _asarray(amplitude_ratio)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = 20.0 * np.log10(a)
    return _return_like(a, out)


def wrap_phase(x: float | np.ndarray) -> float | np.ndarray:
    """Wrap phase (rad) to the principal interval (-pi, pi].

    -pi maps to +pi. NaN passes through. Uses mod-2pi then a shift, so the
    result is exact at multiples of pi up to floating-point representation.
    """
    a = _asarray(x)
    w = np.mod(a, _TWO_PI)          # [0, 2*pi), NaN stays NaN
    w = np.where(w > np.pi, w - _TWO_PI, w)  # (-pi, pi]
    return _return_like(a, w)
