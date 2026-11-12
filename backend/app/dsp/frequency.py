"""Per-frame peak detection and sub-bin refinement.

Public API:
    PeakEstimate                               (dataclass)
    parabolic_offset(alpha, beta, gamma)
    estimate_peaks(spec, band_hz, interpolate)
    candidate_peaks(spec, band_hz, n_max, interpolate)
    phase_frequency_estimate(x_narrow, fs, centre_hz, window_s, hop_s, lowpass_hz)
    bias_study(freq_true_hz, fs, window_s, zero_pad_factor, n_offsets)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import numpy as np
from scipy.signal import butter, hilbert, sosfiltfilt

from app.dsp.spectral import SpectrogramResult


# --------------------------------------------------------------------------- dataclass
@dataclass
class PeakEstimate:
    """Per-frame peak statistics.

    All arrays have shape ``(n_frames,)``; they are NaN (or zero) where the
    estimate is undefined.
    """

    freq_hz: np.ndarray  # refined peak frequency (Hz)
    mag: np.ndarray  # peak linear magnitude (amplitude units)
    mag_db: np.ndarray  # 20·log10(mag)
    width_hz: np.ndarray  # −3 dB width of the peak (Hz); NaN when undefined
    sharpness: np.ndarray  # peak magnitude / median in-band magnitude (≥ 1)
    n_competing: np.ndarray  # other local maxima within 6 dB of the peak (int)
    at_edge: np.ndarray  # peak at first/last in-band bin (unreliable) → True
    ok: np.ndarray  # True ⇔ finite estimate AND not at edge


# --------------------------------------------------------------------------- helpers
def parabolic_offset(
    alpha: np.ndarray, beta: np.ndarray, gamma: np.ndarray
) -> np.ndarray:
    """Sub-bin peak offset from log-magnitudes of 3 adjacent FFT bins.

    ``δ = 0.5 (α − γ) / (α − 2β + γ)`` where α, β, γ are the log-magnitudes
    of the bin to the left, the candidate peak, and the bin to the right.
    A true (concave) peak has ``α − 2β + γ < 0``.  Where the denominator
    is zero or positive (linear / convex spectrum — no peak) δ = 0 is
    returned.  Result is clipped to ``[-0.5, 0.5]``.

    Parameters
    ----------
    alpha, beta, gamma : array_like
        Log-magnitudes; scalar or array, any broadcastable shape.

    Returns
    -------
    np.ndarray
        Sub-bin offset (fraction of one bin).  Same shape as the broadcast
        inputs.
    """
    a = np.asarray(alpha, dtype=np.float64)
    b = np.asarray(beta, dtype=np.float64)
    g = np.asarray(gamma, dtype=np.float64)
    denom = a - 2.0 * b + g
    valid = denom < -1e-30  # concave → real peak
    safe = np.where(valid, denom, -1.0)
    delta = 0.5 * (a - g) / safe
    delta = np.where(valid, delta, 0.0)
    return np.clip(delta, -0.5, 0.5)


# --------------------------------------------------------------------------- peaks
def estimate_peaks(
    spec: SpectrogramResult,
    band_hz: tuple[float, float],
    *,
    interpolate: bool = True,
) -> PeakEstimate:
    """Strongest in-band bin per frame, optionally refined by parabolic
    interpolation on the log-magnitude spectrum.

    Parameters
    ----------
    spec : SpectrogramResult
        Output of :func:`stft_frames`.
    band_hz : (float, float)
        ``(f_lo, f_hi)`` — further restricts the analysis to
        ``[f_lo, f_hi]``.  May be narrower than ``spec.freqs_hz``; the
        effective band is the intersection.
    interpolate : bool, default True
        Apply :func:`parabolic_offset` on log-magnitude to refine the
        frequency.  When False (or at the band edge) the bin centre is used.

    Returns
    -------
    PeakEstimate

    Notes
    -----
    * ``width_hz`` is the −3 dB width (in amplitude: peak / √2).  When the
      contour touches a band edge, width is NaN.
    * ``sharpness`` is ``peak / median(in_band)``.  ≥ 1 by definition.
    * ``n_competing`` counts other local maxima in-band whose magnitude
      exceeds half the peak magnitude (≈ 6 dB amplitude).
    * Frames with ``frame_valid[i] == False`` produce NaN / 0 / False.
    """
    n_frames = spec.mag.shape[0]
    freq_hz = np.full(n_frames, np.nan, dtype=np.float64)
    mag = np.full(n_frames, np.nan, dtype=np.float64)
    mag_db = np.full(n_frames, np.nan, dtype=np.float64)
    width_hz = np.full(n_frames, np.nan, dtype=np.float64)
    sharpness = np.full(n_frames, np.nan, dtype=np.float64)
    n_competing = np.zeros(n_frames, dtype=int)
    at_edge = np.zeros(n_frames, dtype=bool)
    ok = np.zeros(n_frames, dtype=bool)

    lo, hi = band_hz
    if lo > hi:
        raise ValueError(f"band_hz must be (f_lo, f_hi) with f_lo <= f_hi, got {band_hz}")
    band_mask = (spec.freqs_hz >= lo) & (spec.freqs_hz <= hi)
    idx = np.where(band_mask)[0]

    if idx.size == 0 or n_frames == 0:
        return PeakEstimate(
            freq_hz, mag, mag_db, width_hz, sharpness,
            n_competing, at_edge, ok,
        )

    freqs_band = spec.freqs_hz[idx]

    for i in range(n_frames):
        if not spec.frame_valid[i]:
            continue
        m = spec.mag[i, idx]
        if not np.all(np.isfinite(m)):
            continue
        j_peak = int(np.argmax(m))
        m_peak = float(m[j_peak])
        if not (m_peak > 0):
            continue

        # ---- frequency refinement
        if interpolate and 0 < j_peak < m.size - 1:
            alpha = float(np.log(max(m[j_peak - 1], 1e-30)))
            beta = float(np.log(max(m_peak, 1e-30)))
            gamma = float(np.log(max(m[j_peak + 1], 1e-30)))
            delta = float(parabolic_offset(alpha, beta, gamma))
        else:
            delta = 0.0
        freq_hz[i] = float(freqs_band[j_peak]) + delta * spec.bin_spacing_hz
        mag[i] = m_peak
        mag_db[i] = 20.0 * np.log10(m_peak)

        # ---- −3 dB width (in amplitude: peak / √2)
        thresh = m_peak / np.sqrt(2.0)
        left = j_peak
        while left > 0 and m[left - 1] >= thresh:
            left -= 1
        right = j_peak
        while right < m.size - 1 and m[right + 1] >= thresh:
            right += 1
        if left == 0 or right == m.size - 1:
            width_hz[i] = np.nan
        else:
            width_hz[i] = float(right - left) * spec.bin_spacing_hz

        # ---- sharpness
        med = float(np.median(m))
        if med > 0:
            sharpness[i] = m_peak / med

        # ---- n_competing (local maxima within 6 dB)
        comp_thresh = m_peak / 2.0
        n_comp = 0
        for j in range(m.size):
            if j == j_peak:
                continue
            if m[j] < comp_thresh:
                continue
            if j > 0 and m[j] <= m[j - 1]:
                continue
            if j < m.size - 1 and m[j] <= m[j + 1]:
                continue
            n_comp += 1
        n_competing[i] = n_comp

        at_edge[i] = (j_peak == 0) or (j_peak == m.size - 1)
        ok[i] = bool(np.isfinite(freq_hz[i]) and not at_edge[i])

    return PeakEstimate(
        freq_hz=freq_hz,
        mag=mag,
        mag_db=mag_db,
        width_hz=width_hz,
        sharpness=sharpness,
        n_competing=n_competing,
        at_edge=at_edge,
        ok=ok,
    )


def candidate_peaks(
    spec: SpectrogramResult,
    band_hz: tuple[float, float],
    *,
    n_max: int = 3,
    interpolate: bool = True,
) -> list[list[tuple[float, float]]]:
    """Up to ``n_max`` local maxima per frame, sorted by magnitude desc.

    Parameters
    ----------
    spec : SpectrogramResult
    band_hz : (float, float)
    n_max : int, default 3
    interpolate : bool, default True

    Returns
    -------
    list[list[tuple[float, float]]]
        ``out[i]`` is the list of ``(freq_hz, magnitude)`` candidates for
        frame ``i`` (length ≤ ``n_max``), sorted by magnitude descending.
        Empty list if the frame is invalid or has no local maximum.
    """
    if n_max < 1:
        raise ValueError(f"n_max must be >= 1, got {n_max!r}")
    lo, hi = band_hz
    if lo > hi:
        raise ValueError(f"band_hz must be (f_lo, f_hi) with f_lo <= f_hi, got {band_hz}")

    band_mask = (spec.freqs_hz >= lo) & (spec.freqs_hz <= hi)
    idx = np.where(band_mask)[0]
    n_frames = spec.mag.shape[0]
    out: list[list[tuple[float, float]]] = []

    if idx.size == 0:
        return [[] for _ in range(n_frames)]

    freqs_band = spec.freqs_hz[idx]

    for i in range(n_frames):
        if not spec.frame_valid[i]:
            out.append([])
            continue
        m = spec.mag[i, idx]
        if not np.all(np.isfinite(m)):
            out.append([])
            continue
        # local maxima
        local = np.zeros(m.size, dtype=bool)
        if m.size >= 3:
            local[1:-1] = (m[1:-1] > m[:-2]) & (m[1:-1] > m[2:])
        if m.size >= 2:
            local[0] = m[0] > m[1]
            local[-1] = m[-1] > m[-2]
        elif m.size == 1:
            local[0] = True
        cand_idx = np.where(local & (m > 0))[0]
        if cand_idx.size == 0:
            out.append([])
            continue

        order = cand_idx[np.argsort(-m[cand_idx])][:n_max]
        frame_cands: list[tuple[float, float]] = []
        for j in order:
            j = int(j)
            if interpolate and 0 < j < m.size - 1:
                alpha = float(np.log(max(m[j - 1], 1e-30)))
                beta = float(np.log(max(m[j], 1e-30)))
                gamma = float(np.log(max(m[j + 1], 1e-30)))
                delta = float(parabolic_offset(alpha, beta, gamma))
            else:
                delta = 0.0
            f = float(freqs_band[j]) + delta * spec.bin_spacing_hz
            frame_cands.append((f, float(m[j])))
        out.append(frame_cands)

    return out


# --------------------------------------------------------------------------- phase-based IF
def phase_frequency_estimate(
    x_narrow: np.ndarray,
    fs: float,
    centre_hz: float,
    *,
    window_s: float,
    hop_s: float,
    lowpass_hz: float = 0.5,
) -> tuple[np.ndarray, np.ndarray]:
    """Instantaneous-frequency estimate via the analytic-signal phase.

    Computes the analytic signal of ``x_narrow`` (Hilbert transform),
    takes the instantaneous frequency ``f_inst = (1/2π) · dφ/dt`` (in Hz),
    low-pass filters it to ``lowpass_hz``, and averages it over the same
    window grid as :func:`stft_frames`.

    This is an **independent cross-check** for the STFT-peak estimator; it
    is only meaningful for a *narrow-band* input (output of
    :func:`narrowband_filter`).  The ``centre_hz`` argument is accepted for
    API symmetry with :func:`estimate_peaks` and future sanity-checking but
    is not used internally — the phase derivative already returns absolute
    frequency.

    Parameters
    ----------
    x_narrow : array_like
        1-D narrow-band signal at ``fs``.
    fs : float
        Sample rate in Hz (> 0).
    centre_hz : float
        Nominal band centre (unused; validated > 0).
    window_s : float
        Averaging window in seconds, aligned with ``stft_frames`` (same
        first-frame start and hop).
    hop_s : float
        Hop in seconds.
    lowpass_hz : float, default 0.5
        Cut-off of the smoothing low-pass on the instantaneous frequency
        (Hz).  ``<= 0`` disables smoothing.

    Returns
    -------
    times_s : (n_frames,) float64
        Window-centre times (s) — same grid as :func:`stft_frames`.
    freq_hz : (n_frames,) float64
        Mean instantaneous frequency in each window (Hz).

    Edge cases
    ----------
    * ``len(x_narrow) < window_s · fs`` → ``(empty, empty)``.
    * Length ≤ 1 → ValueError.
    """
    arr = np.asarray(x_narrow, dtype=np.float64)
    if arr.ndim != 1:
        raise ValueError(f"x_narrow must be 1-D, got shape {arr.shape}")
    if arr.size < 2:
        raise ValueError("x_narrow must have >= 2 samples")
    if fs <= 0:
        raise ValueError(f"fs must be > 0, got {fs!r}")
    if centre_hz <= 0:
        raise ValueError(f"centre_hz must be > 0, got {centre_hz!r}")
    if window_s <= 0:
        raise ValueError(f"window_s must be > 0, got {window_s!r}")
    if hop_s <= 0:
        raise ValueError(f"hop_s must be > 0, got {hop_s!r}")

    N = int(round(window_s * fs))
    H = int(round(hop_s * fs))
    if N < 1 or H < 1:
        raise ValueError(f"window_s*fs or hop_s*fs rounds to < 1 sample")

    # Instantaneous frequency (sample level)
    analytic = hilbert(arr)
    phase = np.unwrap(np.angle(analytic))
    f_inst = np.empty_like(phase)
    f_inst[0] = 0.0
    f_inst[1:] = np.diff(phase) * fs / (2.0 * np.pi)
    if f_inst.size >= 2:
        f_inst[0] = f_inst[1]  # simple edge fill

    # Optional low-pass
    if lowpass_hz > 0 and 2.0 * lowpass_hz < fs and f_inst.size > 6:
        sos = butter(2, lowpass_hz, btype="low", fs=fs, output="sos")
        padlen = min(3 * (2 * sos.shape[0]), f_inst.size - 1)
        if padlen > 0:
            f_inst = sosfiltfilt(sos, f_inst, padlen=padlen)

    n = arr.shape[0]
    if n < N:
        return np.zeros(0, dtype=np.float64), np.zeros(0, dtype=np.float64)

    n_frames = (n - N) // H + 1
    times_s = np.arange(n_frames, dtype=np.float64) * hop_s + window_s / 2.0
    freq_hz = np.empty(n_frames, dtype=np.float64)
    for i in range(n_frames):
        s = i * H
        freq_hz[i] = float(np.mean(f_inst[s:s + N]))

    return times_s, freq_hz


# --------------------------------------------------------------------------- bias study
def bias_study(
    freq_true_hz: float,
    fs: float,
    window_s: float,
    zero_pad_factor: int,
    n_offsets: int = 50,
) -> dict:
    """Sweep a true tone across one *natural* bin spacing and measure the
    parabolic-interpolator error.

    Used both in tests and in the docs to quantify the achievable accuracy
    of :func:`estimate_peaks` under noiseless conditions.

    The natural bin spacing is ``fs / N`` with ``N = round(window_s · fs)``;
    sweeping across that spacing exercises the full range of peak positions
    relative to the natural FFT grid.

    Parameters
    ----------
    freq_true_hz : float
        Centre frequency of the sweep in Hz.
    fs : float
        Sample rate in Hz.
    window_s : float
        Window length in seconds.
    zero_pad_factor : int
        Zero-padding multiplier (≥ 1).
    n_offsets : int, default 50
        Number of sweep points.

    Returns
    -------
    dict
        ``{"max_abs_error_hz": float, "rms_error_hz": float}`` over the
        sweep, using the middle frame of a 4-window-long noiseless tone.

    Raises
    ------
    ValueError
        If parameters are invalid.
    """
    if freq_true_hz <= 0:
        raise ValueError(f"freq_true_hz must be > 0, got {freq_true_hz!r}")
    if fs <= 0:
        raise ValueError(f"fs must be > 0, got {fs!r}")
    if window_s <= 0:
        raise ValueError(f"window_s must be > 0, got {window_s!r}")
    if zero_pad_factor < 1:
        raise ValueError(f"zero_pad_factor must be >= 1, got {zero_pad_factor!r}")
    if n_offsets < 2:
        raise ValueError(f"n_offsets must be >= 2, got {n_offsets!r}")

    N = int(round(window_s * fs))
    natural_bin = fs / N
    offsets = np.linspace(-0.5, 0.5, n_offsets, endpoint=False) * natural_bin
    n_samples = int(4 * window_s * fs)
    t = np.arange(n_samples, dtype=np.float64) / fs

    # lazy import to keep the module importable without circular deps
    from app.dsp.spectral import stft_frames

    errors: list[float] = []
    for off in offsets:
        f_test = float(freq_true_hz + off)
        x = np.cos(2.0 * np.pi * f_test * t)
        spec = stft_frames(
            x,
            fs,
            window_s=window_s,
            hop_s=window_s / 2.0,
            zero_pad_factor=zero_pad_factor,
            f_lo=f_test - 2.0,
            f_hi=f_test + 2.0,
        )
        if spec.mag.shape[0] == 0:
            continue
        peaks = estimate_peaks(spec, (f_test - 2.0, f_test + 2.0), interpolate=True)
        mid = peaks.freq_hz.size // 2
        if not np.isfinite(peaks.freq_hz[mid]):
            continue
        errors.append(float(peaks.freq_hz[mid] - f_test))

    if not errors:
        return {"max_abs_error_hz": float("nan"), "rms_error_hz": float("nan")}
    err_arr = np.asarray(errors, dtype=np.float64)
    return {
        "max_abs_error_hz": float(np.max(np.abs(err_arr))),
        "rms_error_hz": float(np.sqrt(np.mean(err_arr ** 2))),
    }
