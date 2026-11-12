"""Tests for app.dsp.frequency."""
from __future__ import annotations

import numpy as np
import pytest

from app.dsp.filtering import narrowband_filter
from app.dsp.frequency import (
    bias_study,
    candidate_peaks,
    estimate_peaks,
    parabolic_offset,
    phase_frequency_estimate,
)
from app.dsp.spectral import stft_frames


# --------------------------------------------------------------------------- parabolic_offset
def test_parabolic_offset_symmetric_peak():
    delta = parabolic_offset(np.log(0.5), np.log(1.0), np.log(0.5))
    assert np.isclose(float(delta), 0.0, atol=1e-12)


def test_parabolic_offset_shifted_peak():
    # Peak is slightly to the right (gamma larger than alpha)
    delta = parabolic_offset(np.log(0.4), np.log(1.0), np.log(0.6))
    assert float(delta) > 0.0
    assert abs(float(delta)) <= 0.5


def test_parabolic_offset_guards_bad_denominator():
    # Linear (collinear) points → denom == 0 → returns 0
    delta = parabolic_offset(np.log(1.0), np.log(1.0), np.log(1.0))
    assert float(delta) == 0.0
    # Convex (denom > 0) → returns 0
    delta2 = parabolic_offset(np.log(0.1), np.log(1.0), np.log(0.1))
    # For concave peak denom < 0; here log(0.1)+log(0.1) - 2log(1) < 0 → concave → NOT zero
    # Use literally convex case: β < α,γ
    delta3 = parabolic_offset(np.log(1.0), np.log(0.1), np.log(1.0))
    assert float(delta3) == 0.0


def test_parabolic_offset_clips():
    delta = parabolic_offset(np.log(1e-6), np.log(1.0), np.log(1e-6))
    assert abs(float(delta)) <= 0.5


def test_parabolic_offset_vectorised():
    a = np.log(np.array([0.5, 0.4, 1.0]))
    b = np.log(np.array([1.0, 1.0, 0.1]))
    g = np.log(np.array([0.5, 0.6, 1.0]))
    d = parabolic_offset(a, b, g)
    assert d.shape == (3,)
    assert np.isclose(d[0], 0.0, atol=1e-12)


# --------------------------------------------------------------------------- estimate_peaks
def _make_tone(fs, duration, f_hz):
    n = int(fs * duration)
    t = np.arange(n) / fs
    return np.cos(2 * np.pi * f_hz * t), t


def test_estimate_peaks_noiseless_sub_mhz():
    """Noiseless tone at 100.037 Hz, window 16 s, zero-pad 8 → < 1 mHz error."""
    fs = 240.0
    window_s = 16.0
    x, _ = _make_tone(fs, duration=40.0, f_hz=100.037)
    spec = stft_frames(x, fs, window_s=window_s, hop_s=1.0, zero_pad_factor=8,
                       f_lo=99.0, f_hi=101.0)
    peaks = estimate_peaks(spec, (99.0, 101.0), interpolate=True)
    mid = peaks.freq_hz.size // 2
    err_hz = abs(float(peaks.freq_hz[mid]) - 100.037)
    assert err_hz < 1e-3, f"error={err_hz * 1e3:.3f} mHz"


def test_estimate_peaks_flags_edge():
    fs = 240.0
    window_s = 4.0
    n = int(fs * 20.0)
    t = np.arange(n) / fs
    # Tone exactly at the lower band edge
    x = np.cos(2 * np.pi * 99.0 * t)
    spec = stft_frames(x, fs, window_s=window_s, hop_s=1.0, zero_pad_factor=8,
                       f_lo=99.0, f_hi=99.5)
    peaks = estimate_peaks(spec, (99.0, 99.5))
    # At least some frames should flag the peak as at-edge
    assert peaks.at_edge.any()
    # Those frames must not be "ok"
    assert not peaks.ok[peaks.at_edge].any()


def test_estimate_peaks_two_tones_n_competing():
    fs = 240.0
    window_s = 16.0
    n = int(fs * 40.0)
    t = np.arange(n) / fs
    f_a = 100.1
    f_b = 100.7
    x = np.cos(2 * np.pi * f_a * t) + np.cos(2 * np.pi * f_b * t)
    spec = stft_frames(x, fs, window_s=window_s, hop_s=1.0, zero_pad_factor=8,
                       f_lo=99.0, f_hi=101.0)
    peaks = estimate_peaks(spec, (99.0, 101.0))
    mid = peaks.freq_hz.size // 2
    assert int(peaks.n_competing[mid]) >= 1


def test_estimate_peaks_frames_invalid_gives_nan():
    fs = 240.0
    x = np.zeros(int(fs * 10.0))
    x[100] = np.nan
    spec = stft_frames(x, fs, window_s=4.0, hop_s=1.0, zero_pad_factor=8,
                       f_lo=99.0, f_hi=101.0)
    peaks = estimate_peaks(spec, (99.0, 101.0))
    invalid = ~spec.frame_valid
    if invalid.any():
        assert np.all(np.isnan(peaks.freq_hz[invalid]))
        assert not peaks.ok[invalid].any()


# --------------------------------------------------------------------------- candidate_peaks
def test_candidate_peaks_returns_true_peak_first():
    fs = 240.0
    window_s = 16.0
    n = int(fs * 40.0)
    t = np.arange(n) / fs
    f_true = 100.1
    f_side = 100.7
    x = np.cos(2 * np.pi * f_true * t) + 0.1 * np.cos(2 * np.pi * f_side * t)
    spec = stft_frames(x, fs, window_s=window_s, hop_s=1.0, zero_pad_factor=8,
                       f_lo=99.0, f_hi=101.0)
    cands = candidate_peaks(spec, (99.0, 101.0), n_max=3)
    mid = len(cands) // 2
    assert len(cands[mid]) >= 1
    f_peak, _ = cands[mid][0]
    assert abs(f_peak - f_true) < 0.01


def test_candidate_peaks_empty_on_invalid_frame():
    fs = 240.0
    x = np.zeros(int(fs * 10.0))
    x[200] = np.nan
    spec = stft_frames(x, fs, window_s=4.0, hop_s=1.0, zero_pad_factor=8,
                       f_lo=99.0, f_hi=101.0)
    cands = candidate_peaks(spec, (99.0, 101.0))
    for i in range(len(cands)):
        if not spec.frame_valid[i]:
            assert cands[i] == []


# --------------------------------------------------------------------------- bias_study
def test_bias_study_max_error_under_5_mhz():
    result = bias_study(100.0, fs=240.0, window_s=16.0, zero_pad_factor=8, n_offsets=20)
    assert result["max_abs_error_hz"] < 5e-3, (
        f"max_abs_error_hz={result['max_abs_error_hz'] * 1e3:.3f} mHz"
    )


# --------------------------------------------------------------------------- phase_frequency_estimate
def _ou_modulated_tone(fs, duration, f_centre_hz, f_std_hz, tau_s, seed):
    rng = np.random.default_rng(seed)
    n = int(fs * duration)
    dt = 1.0 / fs
    theta = 1.0 / tau_s
    sigma = f_std_hz * np.sqrt(2.0 * theta)
    df = np.zeros(n)
    noise = rng.standard_normal(n - 1)
    for i in range(1, n):
        df[i] = df[i - 1] - theta * df[i - 1] * dt + sigma * np.sqrt(dt) * noise[i - 1]
    f_inst = f_centre_hz + df
    phase = np.cumsum(2.0 * np.pi * f_inst * dt)
    return np.cos(phase)


def test_phase_frequency_agrees_with_stft_within_10mhz():
    fs = 240.0
    duration = 120.0
    x = _ou_modulated_tone(fs, duration, f_centre_hz=100.05, f_std_hz=0.005,
                          tau_s=30.0, seed=7)
    x_nb = narrowband_filter(x, fs, centre_hz=100.05, half_width_hz=1.5, order=6)

    window_s = 16.0
    hop_s = 1.0
    spec = stft_frames(x_nb, fs, window_s=window_s, hop_s=hop_s, zero_pad_factor=8,
                       f_lo=98.5, f_hi=101.5)
    peaks = estimate_peaks(spec, (98.5, 101.5))
    times_p, freq_p = phase_frequency_estimate(
        x_nb, fs, centre_hz=100.05,
        window_s=window_s, hop_s=hop_s, lowpass_hz=0.5,
    )

    assert times_p.shape == peaks.freq_hz.shape  # same grid
    # Skip edge frames due to filter transients
    margin = 5
    n_compare = min(peaks.freq_hz.size, freq_p.size) - 2 * margin
    assert n_compare > 10
    peaks_slice = peaks.freq_hz[margin:margin + n_compare]
    phase_slice = freq_p[margin:margin + n_compare]
    ok_mask = np.isfinite(peaks_slice) & np.isfinite(phase_slice) & peaks.ok[margin:margin + n_compare]
    assert ok_mask.sum() > 10
    diff = peaks_slice[ok_mask] - phase_slice[ok_mask]
    rms_hz = float(np.sqrt(np.mean(diff ** 2)))
    assert rms_hz < 0.010, f"RMS disagreement {rms_hz * 1e3:.2f} mHz ≥ 10 mHz"


def test_phase_frequency_empty_when_clip_too_short():
    fs = 240.0
    x = np.zeros(100)
    times, freq = phase_frequency_estimate(
        x, fs, centre_hz=100.0, window_s=4.0, hop_s=1.0,
    )
    assert times.size == 0
    assert freq.size == 0


def test_phase_frequency_rejects_bad_params():
    with pytest.raises(ValueError):
        phase_frequency_estimate(np.zeros(10), 240.0, 100.0, window_s=0.0, hop_s=1.0)
    with pytest.raises(ValueError):
        phase_frequency_estimate(np.zeros(10), 240.0, 100.0, window_s=4.0, hop_s=0.0)


# --------------------------------------------------------------------------- error vs window length
def test_error_decreases_with_window_length():
    """32 s window should give smaller median frequency error than 8 s window."""
    fs = 240.0
    f_true = 100.037
    errs_8 = []
    errs_32 = []
    for seed in range(10):
        rng = np.random.default_rng(seed)
        n = int(fs * 60.0)
        t = np.arange(n) / fs
        x = np.cos(2 * np.pi * f_true * t) + 0.3 * rng.standard_normal(n)
        for w, out in ((8.0, errs_8), (32.0, errs_32)):
            spec = stft_frames(x, fs, window_s=w, hop_s=1.0, zero_pad_factor=8,
                               f_lo=99.0, f_hi=101.0)
            peaks = estimate_peaks(spec, (99.0, 101.0))
            valid = peaks.ok
            if valid.sum() == 0:
                out.append(np.nan)
            else:
                med = float(np.median(peaks.freq_hz[valid]))
                out.append(abs(med - f_true))
    errs_8 = np.asarray(errs_8)
    errs_32 = np.asarray(errs_32)
    mask = np.isfinite(errs_8) & np.isfinite(errs_32)
    assert mask.sum() >= 8
    ratios = errs_32[mask] / np.maximum(errs_8[mask], 1e-12)
    assert np.median(ratios) < 1.0, (
        f"median error ratio 32s/8s = {np.median(ratios):.3f} ≥ 1"
    )
