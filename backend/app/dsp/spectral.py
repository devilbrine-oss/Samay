"""Short-time Fourier transform without padding at the tail.

Public API:
    SpectrogramResult          (dataclass)
    stft_frames(x, fs, ...)    -> SpectrogramResult

Conventions
-----------
* Window ``"hann"`` / ``"hamming"`` is periodic (``scipy.signal.get_window``
  with ``fftbins=True``).
* Magnitudes are normalised by ``sum(window)`` so a bin-aligned unit-
  amplitude sinusoid yields a peak magnitude ≈ 0.5 (this is the
  cosine-amplitude / 2 convention).
* Time coordinates are window-*centre* times relative to the first sample:
  ``t_k = k·hop_s + window_s/2``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from scipy.signal import get_window


@dataclass
class SpectrogramResult:
    """Output of :func:`stft_frames`.

    Attributes
    ----------
    freqs_hz : (n_bins,) float64
        Non-negative frequency axis, restricted to ``[f_lo, f_hi]`` when
        those were supplied.
    times_s : (n_frames,) float64
        Window-centre times in seconds from the first sample.
    mag : (n_frames, n_bins) float64
        Linear magnitude, window-gain normalised (amplitude units).
        Invalid frames have NaN everywhere.
    frame_valid : (n_frames,) bool
        ``False`` when the corresponding input frame contained a non-finite
        value (NaN or ±Inf).
    bin_spacing_hz : float
        Spacing of the zero-padded FFT grid: ``fs / (N · zero_pad_factor)``.
    resolution_hz : float
        True resolving power before zero-padding: ``1 / window_s``.
    window_s, hop_s : float
        Window and hop lengths in seconds (nominal config values).
    zero_pad_factor : int
        Zero-padding multiplier.
    fs : float
        Sample rate in Hz.
    """

    freqs_hz: np.ndarray
    times_s: np.ndarray
    mag: np.ndarray
    frame_valid: np.ndarray
    bin_spacing_hz: float
    resolution_hz: float
    window_s: float
    hop_s: float
    zero_pad_factor: int
    fs: float


def _select_window(name: str, n: int) -> np.ndarray:
    """Periodic window of length ``n`` (``fftbins=True``)."""
    if n < 1:
        raise ValueError(f"window length must be >= 1, got {n!r}")
    try:
        return get_window(name, n, fftbins=True).astype(np.float64)
    except (ValueError, KeyError) as exc:
        raise ValueError(f"unsupported window type {name!r}") from exc


def stft_frames(
    x: np.ndarray,
    fs: float,
    *,
    window_s: float,
    hop_s: float,
    window: str = "hann",
    zero_pad_factor: int = 8,
    f_lo: Optional[float] = None,
    f_hi: Optional[float] = None,
) -> SpectrogramResult:
    """Short-time Fourier transform, no tail padding.

    Frames start at samples ``0, H, 2H, …`` while the full window fits;
    incomplete tail frames are dropped, not zero-filled.  Each frame is
    windowed, zero-padded to ``N · zero_pad_factor``, ``rfft``'d and its
    magnitude divided by ``sum(window)`` so a bin-aligned unit-amplitude
    cosine has peak magnitude ≈ 0.5.

    Parameters
    ----------
    x : array_like
        1-D input signal.
    fs : float
        Sample rate in Hz (> 0).
    window_s : float
        Window duration in seconds (> 0).
    hop_s : float
        Hop duration in seconds (> 0).
    window : {"hann", "hamming", …}, default "hann"
        Passed to :func:`scipy.signal.get_window` with ``fftbins=True``.
    zero_pad_factor : int, default 8
        FFT length is ``N · zero_pad_factor``; ``>= 1``.
    f_lo, f_hi : float or None
        Optional band restriction.  If both are given only the bins with
        ``f_lo <= f <= f_hi`` are kept.  If one is ``None`` the band
        is not restricted on that side.

    Returns
    -------
    SpectrogramResult

    Raises
    ------
    ValueError
        If ``fs <= 0``, ``window_s <= 0``, ``hop_s <= 0``,
        ``zero_pad_factor < 1``, ``f_lo > f_hi`` when both given, or ``x``
        is not 1-D.

    Edge cases
    ----------
    * ``len(x) < N`` (clip shorter than one window) → 0 frames, empty
      ``times_s``, ``mag`` with shape ``(0, n_bins)``.
    * non-finite sample in a frame → that frame's ``frame_valid`` is
      ``False`` and its row of ``mag`` is all NaN.

    Memory / complexity
    -------------------
    Frames are materialised in chunks of ~200 MB of complex64 rfft
    output; peak working memory is bounded independent of clip length.
    Complexity: ``O(n_frames · Nfft · log Nfft)``, ``Nfft = N · zero_pad_factor``.
    """
    arr = np.asarray(x, dtype=np.float64)
    if arr.ndim != 1:
        raise ValueError(f"x must be 1-D, got shape {arr.shape}")
    if fs <= 0:
        raise ValueError(f"fs must be > 0, got {fs!r}")
    if window_s <= 0:
        raise ValueError(f"window_s must be > 0, got {window_s!r}")
    if hop_s <= 0:
        raise ValueError(f"hop_s must be > 0, got {hop_s!r}")
    if zero_pad_factor < 1:
        raise ValueError(f"zero_pad_factor must be >= 1, got {zero_pad_factor!r}")
    if f_lo is not None and f_hi is not None and f_lo > f_hi:
        raise ValueError(f"f_lo={f_lo} must be <= f_hi={f_hi}")

    N = int(round(window_s * fs))
    H = int(round(hop_s * fs))
    if N < 1:
        raise ValueError(f"window_s * fs rounds to {N} samples; window too short")
    if H < 1:
        raise ValueError(f"hop_s * fs rounds to {H} samples; hop too short")
    Nfft = N * zero_pad_factor

    # Frequency axis (zero-padded grid)
    freqs_all = np.fft.rfftfreq(Nfft, d=1.0 / fs)
    if f_lo is not None or f_hi is not None:
        lo = f_lo if f_lo is not None else -np.inf
        hi = f_hi if f_hi is not None else np.inf
        band_mask = (freqs_all >= lo) & (freqs_all <= hi)
    else:
        band_mask = np.ones_like(freqs_all, dtype=bool)
    freqs_hz = freqs_all[band_mask]

    n = arr.shape[0]
    if n < N:
        return SpectrogramResult(
            freqs_hz=freqs_hz,
            times_s=np.zeros(0, dtype=np.float64),
            mag=np.zeros((0, freqs_hz.shape[0]), dtype=np.float64),
            frame_valid=np.zeros(0, dtype=bool),
            bin_spacing_hz=fs / Nfft,
            resolution_hz=1.0 / window_s,
            window_s=window_s,
            hop_s=hop_s,
            zero_pad_factor=zero_pad_factor,
            fs=fs,
        )

    n_frames = (n - N) // H + 1
    w = _select_window(window, N)
    w_sum = float(np.sum(w))
    if w_sum == 0:
        raise ValueError(f"window {window!r} has zero sum; cannot normalise")

    frames_view = sliding_window_view(arr, N)[::H]  # shape (n_frames, N), no copy

    n_bins = int(freqs_hz.shape[0])
    mag = np.empty((n_frames, n_bins), dtype=np.float64)
    frame_valid = np.empty(n_frames, dtype=bool)

    # Chunk to bound peak memory.
    bytes_per_frame = (Nfft // 2 + 1) * 16  # complex128
    chunk = max(1, int(2e8 / bytes_per_frame))

    for i0 in range(0, n_frames, chunk):
        i1 = min(i0 + chunk, n_frames)
        blk = frames_view[i0:i1] * w[None, :]  # (b, N) copy
        finite = np.all(np.isfinite(blk), axis=1)
        blk_safe = np.where(np.isfinite(blk), blk, 0.0)
        fft_out = np.fft.rfft(blk_safe, n=Nfft, axis=1)
        mag_blk = np.abs(fft_out[:, band_mask]) / w_sum
        if n_bins > 0:
            mag_blk[~finite, :] = np.nan
        mag[i0:i1] = mag_blk
        frame_valid[i0:i1] = finite

    times_s = np.arange(n_frames, dtype=np.float64) * hop_s + window_s / 2.0

    return SpectrogramResult(
        freqs_hz=freqs_hz,
        times_s=times_s,
        mag=mag,
        frame_valid=frame_valid,
        bin_spacing_hz=fs / Nfft,
        resolution_hz=1.0 / window_s,
        window_s=window_s,
        hop_s=hop_s,
        zero_pad_factor=zero_pad_factor,
        fs=fs,
    )
