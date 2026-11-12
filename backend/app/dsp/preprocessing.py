"""Low-level signal conditioning: DC removal and anti-aliased downsampling.

Public functions:
    remove_dc(x)                                    -> np.ndarray
    to_work_rate(x, fs_in, centre_hz, factor, ...)  -> (y, fs_work_actual)
    work_rate_for(fs_in, centre_hz, factor)         -> float

All functions are pure (arrays in → arrays out). No file / network side effects.
"""
from __future__ import annotations

from fractions import Fraction

import numpy as np
from scipy.signal import resample_poly


def remove_dc(x: np.ndarray) -> np.ndarray:
    """Subtract the sample mean and return a float64 copy of ``x``.

    Parameters
    ----------
    x : array_like
        Input samples (any numeric dtype, 1-D).

    Returns
    -------
    np.ndarray
        float64 array of the same shape with zero mean.  The input array is
        never modified.

    Edge cases
    ----------
    * empty array           -> returns an empty float64 array
    * single sample         -> returns ``[0.0]``
    * all-NaN array         -> returns array of NaN (mean is NaN, subtraction
                                leaves NaN)
    """
    arr = np.asarray(x, dtype=np.float64)
    if arr.size == 0:
        return arr.copy()
    return arr - np.mean(arr)


def work_rate_for(fs_in: float, centre_hz: float, factor: float = 2.4) -> float:
    """Return the *actual* work rate that :func:`to_work_rate` will produce.

    The target work rate is ``factor * centre_hz``; the achieved rate is
    ``fs_in * up / down`` where ``(up, down)`` is the bounded rational
    approximation of ``target / fs_in`` from
    ``Fraction(...).limit_denominator(2000)``.  Because of the denominator
    bound the achieved rate can differ slightly from the target.

    Raises
    ------
    ValueError
        If ``fs_in <= 0``, ``centre_hz <= 0``, ``factor <= 0``, or
        ``fs_in < target`` (downsampling impossible / not useful).
    """
    if fs_in <= 0:
        raise ValueError(f"fs_in must be > 0, got {fs_in!r}")
    if centre_hz <= 0:
        raise ValueError(f"centre_hz must be > 0, got {centre_hz!r}")
    if factor <= 0:
        raise ValueError(f"factor must be > 0, got {factor!r}")
    target = float(factor) * float(centre_hz)
    if fs_in < target:
        raise ValueError(
            f"fs_in ({fs_in}) is below the target work rate ({target}); "
            "cannot downsample to a higher rate."
        )
    frac = Fraction(target / fs_in).limit_denominator(2000)
    up, down = frac.numerator, frac.denominator
    return float(fs_in) * up / down


def to_work_rate(
    x: np.ndarray,
    fs_in: float,
    centre_hz: float,
    factor: float = 2.4,
    *,
    kaiser_beta: float = 8.0,
) -> tuple[np.ndarray, float]:
    """Anti-aliased rational resampling to ≈ ``factor * centre_hz``.

    The target work rate is ``factor * centre_hz``.  The rational up/down
    ratio is chosen as ``Fraction(target/fs_in).limit_denominator(2000)``.
    The actual achieved rate is returned alongside the resampled signal —
    callers must use that number, never the nominal target.

    Parameters
    ----------
    x : array_like
        Input signal, 1-D, any real numeric dtype.
    fs_in : float
        Input sample rate in Hz (> 0).
    centre_hz : float
        Centre of the band of interest, in Hz (> 0).
    factor : float, default 2.4
        Oversampling factor relative to the band centre.  ENFSI guidance
        suggests ≈ 2.4 × centre frequency.  ``factor <= 0`` → ValueError.
    kaiser_beta : float, default 8.0
        Kaiser window shape parameter for ``resample_poly``'s anti-alias
        filter.

    Returns
    -------
    y : np.ndarray (float64)
        Resampled signal.  Contains no NaN unless the input contained NaN
        (in which case they propagate locally).
    fs_work_hz : float
        Actual achieved sample rate in Hz, ``fs_in * up / down``.

    Raises
    ------
    ValueError
        If any parameter is non-positive, or ``fs_in < factor * centre_hz``.

    Memory
    ------
    ``scipy.signal.resample_poly`` upsamples internally by ``up``; peak
    memory is therefore roughly ``3 × len(x) × up`` floats.  For audio
    inputs (44.1/48 kHz → ~240 Hz) ``up`` is typically 1–4 so this is a
    few × the input size, not an explosion.

    Notes
    -----
    Rational resampling followed by anti-alias filtering is exactly what
    ``resample_poly`` does (polyphase FIR with a Kaiser-windowed sinc).
    We do *not* use ``scipy.signal.decimate`` because it requires an
    integer factor and would not let us hit an arbitrary work rate.
    """
    arr = np.asarray(x, dtype=np.float64)
    if arr.ndim != 1:
        raise ValueError(f"x must be 1-D, got shape {arr.shape}")

    fs_work_target = work_rate_for(fs_in, centre_hz, factor)  # validates too
    target = float(factor) * float(centre_hz)
    frac = Fraction(target / fs_in).limit_denominator(2000)
    up, down = frac.numerator, frac.denominator

    y = resample_poly(arr, up, down, window=("kaiser", kaiser_beta))
    fs_work_actual = float(fs_in) * up / down
    return y.astype(np.float64, copy=False), fs_work_actual
