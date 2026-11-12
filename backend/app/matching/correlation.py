"""Masked normalised cross-correlation over all lags (CONTRACT v1.0).

Implements the blueprint's masked NCC:  per lag τ,
    ρ(τ) = Σ (x_i − x̄_τ)(y_{i+τ} − ȳ_τ) / sqrt(Σ(x_i − x̄_τ)² · Σ(y_{i+τ} − ȳ_τ)²)
where the sums run over the jointly-valid positions (mx[i] & my[i+τ]).

The means x̄_τ and ȳ_τ are computed over that same overlap — this is exactly
what the standard formula gives. To reduce FFT cancellation error we subtract
the *global* valid mean from each input before correlating; this does not
change the mathematical value of ρ(τ), because the centring is invariant to a
constant offset.

The fast path uses `scipy.signal.fftconvolve` on padded 0/1 masks
(Padfield masked normalised cross-correlation). The slow path (`_direct`) is a
straightforward O(R·L) reference used only in tests.

Conventions (from 00_CONTEXT §5 / 01_CONTRACTS §1):
  * `x` is the AUDIO trace of length L, `y` is the REFERENCE of length R ≥ L.
  * lag τ: x[i] ↔ y[i+τ]; lags range 0..R-L (inclusive) unless `lag_range`
    restricts the intersection.
  * invalid entries have `freq_hz = NaN` and `valid=False` (the prepared
    trace keeps the same length).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np
from scipy.signal import fftconvolve


@dataclass
class NCCResult:
    """Output of a masked normalised cross-correlation sweep.

    Attributes
    ----------
    lags : np.ndarray  (int64)
        Sample lags, 0 .. R-L (inclusive), or the intersection with `lag_range`.
    rho : np.ndarray  (float64)
        Normalised correlation per lag, clipped to [-1, 1]. NaN where any
        constraint is violated (min_overlap, min_valid_fraction, den ≈ 0).
    overlap : np.ndarray  (int64)
        Number of jointly-valid samples per lag.
    valid_fraction : np.ndarray  (float64)
        overlap / L (L = length of x).
    """

    lags: np.ndarray
    rho: np.ndarray
    overlap: np.ndarray
    valid_fraction: np.ndarray


# --------------------------------------------------------------------------- helpers


def _as_1d(name: str, arr: np.ndarray, dtype) -> np.ndarray:
    out = np.asarray(arr, dtype=dtype)
    if out.ndim != 1:
        raise ValueError(f"{name} must be 1-D, got shape {out.shape}")
    return out


def _prepare_inputs(
    x: np.ndarray,
    mx: np.ndarray,
    y: np.ndarray,
    my: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Validate shapes, detrend by global valid mean, zero where masked."""
    x = _as_1d("x", x, np.float64)
    y = _as_1d("y", y, np.float64)
    mx = _as_1d("mx", mx, bool)
    my = _as_1d("my", my, bool)
    if len(x) != len(mx) or len(y) != len(my):
        raise ValueError("mask length must match value length")
    if len(x) == 0 or len(y) == 0:
        raise ValueError("empty inputs are not allowed")
    if len(x) > len(y):
        raise ValueError(f"audio (x, length {len(x)}) must be <= reference (y, length {len(y)})")

    if mx.any():
        x = x - float(x[mx].mean())
    if my.any():
        y = y - float(y[my].mean())
    xm = np.where(mx, x, 0.0)
    ym = np.where(my, y, 0.0)
    return x, y, mx, my, xm, ym


def _corr_valid(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Cross-correlation `corr(a,b)[k] = sum_i a[i]*b[i+k]`, k in [0, len(b)-len(a)].

    Requires len(b) >= len(a) (valid convolution window).
    """
    if len(a) > len(b):
        raise ValueError("len(a) > len(b) in _corr_valid")
    if len(a) == 0:
        return np.zeros(len(b) + 1, dtype=np.float64)
    out = fftconvolve(
        np.ascontiguousarray(b, dtype=np.float64),
        np.ascontiguousarray(a[::-1], dtype=np.float64),
        mode="valid",
    )
    expected = len(b) - len(a) + 1
    if out.shape[0] != expected:  # pragma: no cover - defensive
        raise RuntimeError(f"fftconvolve returned {out.shape[0]} != {expected}")
    return out.astype(np.float64, copy=False)


# --------------------------------------------------------------------------- fast path


def masked_ncc(
    x: np.ndarray,
    mx: np.ndarray,
    y: np.ndarray,
    my: np.ndarray,
    *,
    min_overlap: int,
    min_valid_fraction: float,
    lag_range: Optional[tuple[int, int]] = None,
) -> NCCResult:
    """Masked normalised cross-correlation over all lags (FFT implementation).

    Complexity is O(R · log R) per call (6 FFT correlations), independent of L.

    Parameters
    ----------
    x, y : 1-D float64 arrays
        Audio trace (length L) and reference trace (length R ≥ L).
    mx, my : 1-D bool arrays
        Valid masks; invalid entries are ignored via the joint mask.
    min_overlap : int
        Minimum number of jointly-valid samples required (else NaN).
    min_valid_fraction : float
        Minimum overlap / L required (else NaN).
    lag_range : (int, int) or None
        Restrict the returned `lags` to the inclusive range [lo, hi] ∩ [0, R-L].

    Notes
    -----
    * Inputs are detrended by their *global valid* mean first — this reduces
      FFT cancellation error and does not change ρ (see module docstring).
    * FFT round-off in the count `N` is corrected by rounding to the nearest
      integer.
    * `den` smaller than 1e-12·(Sxx_c + Syy_c) ⇒ NaN (protects against constant
      signal where correlation is undefined).
    """
    x, y, mx, my, xm, ym = _prepare_inputs(x, mx, y, my)
    L = len(x)
    R = len(y)

    mxf = mx.astype(np.float64)
    myf = my.astype(np.float64)

    N = _corr_valid(mxf, myf)
    N_int = np.rint(N).astype(np.int64)
    Sx = _corr_valid(xm, myf)
    Sy = _corr_valid(mxf, ym)
    Sxy = _corr_valid(xm, ym)
    Sxx = _corr_valid(xm * xm, myf)
    Syy = _corr_valid(mxf, ym * ym)

    with np.errstate(divide="ignore", invalid="ignore"):
        Nf = N_int.astype(np.float64)
        N_safe = np.where(Nf > 0, Nf, np.nan)
        Sxx_c = Sxx - Sx * Sx / N_safe
        Syy_c = Syy - Sy * Sy / N_safe
        Sxy_c = Sxy - Sx * Sy / N_safe
        Sxx_c = np.maximum(Sxx_c, 0.0)
        Syy_c = np.maximum(Syy_c, 0.0)
        den = np.sqrt(Sxx_c * Syy_c)
        rho = Sxy_c / den

    finite = np.isfinite(rho)
    rho = np.where(finite, np.clip(rho, -1.0, 1.0), rho)

    scale = Sxx_c + Syy_c + 1e-300
    invalid = (
        (N_int < int(min_overlap))
        | (N_int.astype(np.float64) / float(L) < float(min_valid_fraction))
        | (~np.isfinite(rho))
        | (den < 1e-12 * scale)
    )
    rho = np.where(invalid, np.nan, rho)

    lags_full = np.arange(R - L + 1, dtype=np.int64)
    valid_frac = N_int.astype(np.float64) / float(L)

    if lag_range is None:
        return NCCResult(lags=lags_full, rho=rho, overlap=N_int, valid_fraction=valid_frac)

    lo, hi = int(lag_range[0]), int(lag_range[1])
    lo = max(lo, 0)
    hi = min(hi, R - L)
    if lo > hi:
        return NCCResult(
            lags=np.array([], dtype=np.int64),
            rho=np.array([], dtype=np.float64),
            overlap=np.array([], dtype=np.int64),
            valid_fraction=np.array([], dtype=np.float64),
        )
    sl = slice(lo, hi + 1)
    return NCCResult(
        lags=lags_full[sl],
        rho=rho[sl],
        overlap=N_int[sl],
        valid_fraction=valid_frac[sl],
    )


# --------------------------------------------------------------------------- slow path (tests)


def masked_ncc_direct(
    x: np.ndarray,
    mx: np.ndarray,
    y: np.ndarray,
    my: np.ndarray,
    *,
    min_overlap: int,
    min_valid_fraction: float,
    lag_range: Optional[tuple[int, int]] = None,
) -> NCCResult:
    """O(R·L) reference implementation of `masked_ncc` — used only in tests."""
    x, y, mx, my, _xm, _ym = _prepare_inputs(x, mx, y, my)
    L = len(x)
    R = len(y)

    lo = 0
    hi = R - L
    if lag_range is not None:
        lo = max(int(lag_range[0]), 0)
        hi = min(int(lag_range[1]), R - L)
    if lo > hi:
        return NCCResult(
            lags=np.array([], dtype=np.int64),
            rho=np.array([], dtype=np.float64),
            overlap=np.array([], dtype=np.int64),
            valid_fraction=np.array([], dtype=np.float64),
        )

    lags = np.arange(lo, hi + 1, dtype=np.int64)
    rho = np.full(len(lags), np.nan, dtype=np.float64)
    overlap = np.zeros(len(lags), dtype=np.int64)

    for idx, lag in enumerate(lags):
        m = mx & my[lag : lag + L]
        n = int(m.sum())
        overlap[idx] = n
        if n < int(min_overlap) or (n / L) < float(min_valid_fraction):
            continue
        xs = x[m]
        ys = y[lag : lag + L][m]
        sx = float(xs.sum())
        sy = float(ys.sum())
        sxx = float((xs * xs).sum())
        syy = float((ys * ys).sum())
        sxy = float((xs * ys).sum())
        vx = max(sxx - sx * sx / n, 0.0)
        vy = max(syy - sy * sy / n, 0.0)
        den = float(np.sqrt(vx * vy))
        if den < 1e-12 * (vx + vy + 1e-300):
            continue
        rho[idx] = (sxy - sx * sy / n) / den

    finite = np.isfinite(rho)
    rho = np.where(finite, np.clip(rho, -1.0, 1.0), rho)
    return NCCResult(
        lags=lags,
        rho=rho,
        overlap=overlap,
        valid_fraction=overlap.astype(np.float64) / float(L),
    )
