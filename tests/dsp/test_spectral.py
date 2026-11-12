"""Tests for app.dsp.spectral.stft_frames."""
from __future__ import annotations

import numpy as np
import pytest

from app.dsp.spectral import SpectrogramResult, stft_frames


def test_unit_sinusoid_peak_magnitude_is_half():
    """Bin-aligned unit cosine → peak magnitude ≈ 0.5 (amplitude/2 convention)."""
    fs = 1000.0
    window_s = 0.1  # N = 100
    N = 100
    zpf = 8
    n = 3 * N
    t = np.arange(n) / fs
    # 10 Hz is aligned to zero-padded bin k = 10 * N * zpf / fs = 8
    f0 = 10.0
    x = np.cos(2 * np.pi * f0 * t)
    spec = stft_frames(x, fs, window_s=window_s, hop_s=0.05, window="hann",
                       zero_pad_factor=zpf)
    mid = spec.mag.shape[0] // 2
    peak = float(spec.mag[mid].max())
    assert np.isclose(peak, 0.5, atol=0.02), f"peak={peak}"


def test_bin_spacing_and_resolution():
    fs = 1000.0
    window_s = 0.1
    zpf = 8
    N = 100
    x = np.zeros(500)
    spec = stft_frames(x, fs, window_s=window_s, hop_s=0.05, zero_pad_factor=zpf)
    assert np.isclose(spec.bin_spacing_hz, fs / (N * zpf))
    assert np.isclose(spec.resolution_hz, 1.0 / window_s)
    assert spec.window_s == window_s
    assert spec.hop_s == 0.05
    assert spec.fs == fs


def test_centre_times_and_hop():
    fs = 1000.0
    window_s = 0.1
    hop_s = 0.05
    n = 1000
    x = np.random.default_rng(0).standard_normal(n)
    spec = stft_frames(x, fs, window_s=window_s, hop_s=hop_s, zero_pad_factor=4)
    assert np.isclose(spec.times_s[0], window_s / 2.0)
    assert np.allclose(np.diff(spec.times_s), hop_s)


def test_frame_count_matches_formula():
    fs = 1000.0
    window_s = 0.1
    hop_s = 0.05
    N = 100
    H = 50
    n = 1000
    x = np.random.default_rng(0).standard_normal(n)
    spec = stft_frames(x, fs, window_s=window_s, hop_s=hop_s, zero_pad_factor=4)
    expected = (n - N) // H + 1
    assert spec.mag.shape[0] == expected
    assert spec.times_s.size == expected
    assert spec.frame_valid.size == expected


def test_empty_when_clip_shorter_than_window():
    fs = 1000.0
    x = np.zeros(50)  # window needs 100 samples
    spec = stft_frames(x, fs, window_s=0.1, hop_s=0.05, zero_pad_factor=4)
    assert spec.mag.shape[0] == 0
    assert spec.times_s.size == 0
    assert spec.frame_valid.size == 0
    # freqs_hz still meaningful
    assert spec.freqs_hz.ndim == 1


def test_nonfinite_marks_only_frames_containing_it():
    fs = 1000.0
    window_s = 0.1
    hop_s = 0.05
    N = 100
    H = 50
    n = 500
    x = np.random.default_rng(0).standard_normal(n)
    # Place NaN in the middle of frame 3 (starts at 150, spans 150..249)
    x[200] = np.nan
    spec = stft_frames(x, fs, window_s=window_s, hop_s=hop_s, zero_pad_factor=4)
    # frame i spans [i*H, i*H + N - 1]
    # frame 3: 150..249 includes 200 → invalid
    assert not spec.frame_valid[3]
    # frame 0: 0..99 → valid
    assert spec.frame_valid[0]
    # frame 2: 100..199 → does NOT contain 200
    assert spec.frame_valid[2]
    # frame 4: 200..299 → contains 200
    assert not spec.frame_valid[4]
    # invalid frames have NaN mag
    assert np.all(np.isnan(spec.mag[3]))
    assert np.all(np.isnan(spec.mag[4]))


def test_band_restriction_reduces_bin_count():
    fs = 1000.0
    x = np.zeros(500)
    spec_full = stft_frames(x, fs, window_s=0.1, hop_s=0.05, zero_pad_factor=4)
    spec_band = stft_frames(x, fs, window_s=0.1, hop_s=0.05, zero_pad_factor=4,
                            f_lo=100.0, f_hi=200.0)
    assert spec_band.freqs_hz.size < spec_full.freqs_hz.size
    assert spec_band.freqs_hz.min() >= 100.0
    assert spec_band.freqs_hz.max() <= 200.0


def test_rejects_bad_params():
    x = np.zeros(1000)
    with pytest.raises(ValueError):
        stft_frames(x, fs=0.0, window_s=0.1, hop_s=0.05)
    with pytest.raises(ValueError):
        stft_frames(x, fs=1000.0, window_s=0.0, hop_s=0.05)
    with pytest.raises(ValueError):
        stft_frames(x, fs=1000.0, window_s=0.1, hop_s=0.0)
    with pytest.raises(ValueError):
        stft_frames(x, fs=1000.0, window_s=0.1, hop_s=0.05, zero_pad_factor=0)
    with pytest.raises(ValueError):
        stft_frames(x, fs=1000.0, window_s=0.1, hop_s=0.05, f_lo=200.0, f_hi=100.0)
    with pytest.raises(ValueError):
        stft_frames(np.zeros((10, 10)), fs=1000.0, window_s=0.1, hop_s=0.05)
