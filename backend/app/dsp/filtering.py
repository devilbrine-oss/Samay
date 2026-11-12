"""Narrow-band Butterworth filtering and edge-settling helpers.

Public functions:
    design_bandpass_sos(fs, f_lo, f_hi, order)
    narrowband_filter(x, fs, centre_hz, half_width_hz, order)
    settle_time_s(fs, f_lo, order)
    edge_mask(n, fs, settle_s)
"""
from __future__ import annotations

import numpy as np
from scipy.signal import butter, sosfiltfilt


def design_bandpass_sos(
    fs: float, f_lo: float, f_hi: float, order: int = 6
) -> np.ndarray:
    """Butterworth band-pass filter in second-order-sections form.

    Parameters
    ----------
    fs : float
        Sample rate in Hz.  Must be > 2 · f_hi (Nyquist condition).
    f_lo, f_hi : float
        Band edges in Hz.  ``0 < f_lo < f_hi < fs/2``.
    order : int, default 6
        Filter order **per direction** (see note).  ``order >= 1``.

    Returns
    -------
    np.ndarray
        SOS array of shape ``(n_sections, 6)``.

    Raises
    ------
    ValueError
        If ``fs <= 0``, band edges invalid, or edges not below Nyquist.

    Notes
    -----
    For ``btype='bandpass'``, ``scipy.signal.butter(N, ...)`` produces a
    filter with ``2·N`` poles (``N`` complex conjugate pairs).  A zero-phase
    ``sosfiltfilt`` therefore applies an effective magnitude-squared response
    of order ``4·N``.
    """
    if fs <= 0:
        raise ValueError(f"fs must be > 0, got {fs!r}")
    if order < 1:
        raise ValueError(f"order must be >= 1, got {order!r}")
    nyq = fs / 2.0
    if not (0 < f_lo < f_hi < nyq):
        raise ValueError(
            f"band edges must satisfy 0 < f_lo < f_hi < fs/2={nyq}, "
            f"got f_lo={f_lo!r}, f_hi={f_hi!r}"
        )
    return butter(order, [f_lo, f_hi], btype="bandpass", fs=fs, output="sos")


def narrowband_filter(
    x: np.ndarray,
    fs: float,
    centre_hz: float,
    half_width_hz: float,
    order: int = 6,
) -> np.ndarray:
    """Zero-phase narrow-band Butterworth band-pass.

    Parameters
    ----------
    x : array_like
        Input signal, 1-D.
    fs : float
        Sample rate in Hz.
    centre_hz : float
        Band centre in Hz (> 0).
    half_width_hz : float
        Half of the pass-band width in Hz (> 0).  Passband is
        ``[centre - half_width, centre + half_width]``.
    order : int, default 6
        Butterworth order per direction; ``sosfiltfilt`` is zero-phase.

    Returns
    -------
    np.ndarray
        Filtered signal, same length as ``x``, float64.  Zero-phase: the
        group delay is compensated (peak time unchanged for a tone).

    Raises
    ------
    ValueError
        If band edges are invalid w.r.t. Nyquist or if parameters are
        non-positive.

    Notes
    -----
    Uses ``scipy.signal.sosfiltfilt`` (forward + reverse pass) which has
    magnitude-squared response and zero phase but introduces transients
    near the array edges — callers should mask those out (see
    :func:`settle_time_s` / :func:`edge_mask`).
    """
    arr = np.asarray(x, dtype=np.float64)
    if arr.ndim != 1:
        raise ValueError(f"x must be 1-D, got shape {arr.shape}")
    if centre_hz <= 0:
        raise ValueError(f"centre_hz must be > 0, got {centre_hz!r}")
    if half_width_hz <= 0:
        raise ValueError(f"half_width_hz must be > 0, got {half_width_hz!r}")
    f_lo = centre_hz - half_width_hz
    f_hi = centre_hz + half_width_hz
    sos = design_bandpass_sos(fs, f_lo, f_hi, order=order)
    return sosfiltfilt(sos, arr)


def settle_time_s(fs: float, f_lo: float, order: int) -> float:
    """Conservative estimate of the filter edge-settling time, in seconds.

    Formula
    -------
    ``settle_s = 5 · order / (2π · f_lo) + 1.0``

    Justification
    -------------
    The slowest pole of a Butterworth band-pass with lower cut-off ``f_lo``
    has a real part of order ``2π · f_lo`` (worst case: the filter
    degenerates toward a low-pass at ``f_lo``).  Five time constants are
    conventionally considered "settled".  ``sosfiltfilt`` performs a
    forward and a reverse pass (zero-phase), doubling the effective
    duration — the ``order`` multiplier accounts for the cascade of n
    second-order sections and we add a fixed 1 s margin for the ringing
    of narrow-band filters where the bandwidth (unknown to this
    signature) is much smaller than ``f_lo``.

    Parameters
    ----------
    fs : float
        Sample rate in Hz (unused except for validation).
    f_lo : float
        Lower band edge in Hz (> 0).
    order : int
        Filter order per direction (>= 1).

    Returns
    -------
    float
        Settling time in seconds, positive and finite.

    Raises
    ------
    ValueError
        If ``fs <= 0``, ``f_lo <= 0``, or ``order < 1``.
    """
    if fs <= 0:
        raise ValueError(f"fs must be > 0, got {fs!r}")
    if f_lo <= 0:
        raise ValueError(f"f_lo must be > 0, got {f_lo!r}")
    if order < 1:
        raise ValueError(f"order must be >= 1, got {order!r}")
    return float(5.0 * order / (2.0 * np.pi * f_lo) + 1.0)


def edge_mask(n: int, fs: float, settle_s: float) -> np.ndarray:
    """Boolean mask that is ``False`` within ``settle_s`` of either edge.

    Parameters
    ----------
    n : int
        Number of samples.
    fs : float
        Sample rate in Hz (> 0).
    settle_s : float
        Settling time in seconds (>= 0).

    Returns
    -------
    np.ndarray (bool, shape (n,))
        ``True`` where the filtered signal is in its steady state.

    Raises
    ------
    ValueError
        If ``n < 0``, ``fs <= 0``, or ``settle_s < 0``.
    """
    if n < 0:
        raise ValueError(f"n must be >= 0, got {n!r}")
    if fs <= 0:
        raise ValueError(f"fs must be > 0, got {fs!r}")
    if settle_s < 0:
        raise ValueError(f"settle_s must be >= 0, got {settle_s!r}")
    mask = np.ones(int(n), dtype=bool)
    margin = int(np.ceil(settle_s * fs))
    if margin <= 0 or n == 0:
        return mask
    if 2 * margin >= n:
        return np.zeros(int(n), dtype=bool)
    mask[:margin] = False
    mask[-margin:] = False
    return mask
