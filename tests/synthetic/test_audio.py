"""Tests for app.synthetic.audio."""
from __future__ import annotations

from datetime import datetime, timezone

import numpy as np
import pytest

from app.synthetic.audio import (AudioSynthParams, HarmonicSpec,
                                 synthesize_enf_audio, write_wav)
from app.synthetic.grid import GridParams, make_grid_trace


def _const_trace(f0_hz: float, duration_s: float = 60.0):
    t0 = datetime(2026, 11, 10, 10, 0, 0, tzinfo=timezone.utc)
    return make_grid_trace(duration_s, 1.0,
                           params=GridParams(ou_std_hz=0.0, slow_std_hz=0.0,
                                             mean_offset_hz=f0_hz - 50.0),
                           seed=0, t0_utc=t0)


def _peak_near(x: np.ndarray, fs: float, centre_hz: float, half_band_hz: float = 5.0):
    n = len(x)
    X = np.fft.rfft(x * np.hanning(n))
    mag = np.abs(X)
    freqs = np.fft.rfftfreq(n, 1.0 / fs)
    mask = (freqs >= centre_hz - half_band_hz) & (freqs <= centre_hz + half_band_hz)
    idx = np.where(mask)[0]
    if idx.size == 0:
        raise AssertionError("empty search band")
    j = int(idx[np.argmax(mag[idx])])
    # Parabolic interpolation on log-magnitude
    if 0 < j < len(mag) - 1:
        a = np.log(mag[j - 1] + 1e-30)
        b = np.log(mag[j] + 1e-30)
        c = np.log(mag[j + 1] + 1e-30)
        denom = (a - 2 * b + c)
        delta = 0.5 * (a - c) / denom if denom != 0 else 0.0
        df = freqs[1] - freqs[0]
        return freqs[j] + delta * df, float(mag[j])
    return freqs[j], float(mag[j])


def test_peak_at_100hz_constant_50():
    fs = 8000.0
    tr = _const_trace(50.0, 60.0)
    params = AudioSynthParams(fs_hz=fs, harmonics=[HarmonicSpec(2, -6.0)],
                              noise_kind="white", noise_rms=0.02,
                              peak_normalize=0.9)
    samples, _ = synthesize_enf_audio(tr, params, duration_s=60.0, seed=0)
    f_peak, _ = _peak_near(samples, fs, 100.0, 1.0)
    assert abs(f_peak - 100.0) < 0.02, f_peak


def test_peak_at_100p2_constant_50p1():
    fs = 8000.0
    tr = _const_trace(50.1, 60.0)
    params = AudioSynthParams(fs_hz=fs, harmonics=[HarmonicSpec(2, -6.0), HarmonicSpec(3, -10.0)],
                              noise_kind="white", noise_rms=0.02,
                              peak_normalize=0.9)
    samples, _ = synthesize_enf_audio(tr, params, duration_s=60.0, seed=0)
    f_peak2, _ = _peak_near(samples, fs, 100.2, 0.5)
    f_peak3, _ = _peak_near(samples, fs, 150.3, 0.5)
    assert abs(f_peak2 - 100.2) < 0.02, f_peak2
    assert abs(f_peak3 - 150.3) < 0.02, f_peak3


def test_determinism():
    fs = 4000.0
    tr = _const_trace(50.0, 10.0)
    params = AudioSynthParams(fs_hz=fs, noise_kind="white", noise_rms=0.02)
    a, _ = synthesize_enf_audio(tr, params, duration_s=10.0, seed=7)
    b, _ = synthesize_enf_audio(tr, params, duration_s=10.0, seed=7)
    assert np.array_equal(a, b)
    c, _ = synthesize_enf_audio(tr, params, duration_s=10.0, seed=8)
    assert not np.allclose(a, c)


def test_phase_continuity_2nd_harmonic_only():
    # No noise, only k=2 harmonic -> signal = A*cos(2*pi*2*integral f0 dt)
    # Hilbert instantaneous frequency must match 2*f0(t) closely.
    from scipy.signal import hilbert
    fs = 8000.0
    tr = _const_trace(50.0, 20.0)  # constant 50 Hz
    params = AudioSynthParams(fs_hz=fs, harmonics=[HarmonicSpec(2, -6.0, phase0_rad=0.0)],
                              noise_kind="white", noise_rms=0.0,
                              peak_normalize=0.9)
    samples, _ = synthesize_enf_audio(tr, params, duration_s=20.0, seed=0)
    # Instantaneous phase via Hilbert (band-limited, positive freq only)
    analytic = hilbert(samples)
    phase_unwrapped = np.unwrap(np.angle(analytic))
    # Instantaneous frequency = d(phase)/dt / (2*pi), with finite-diff
    f_inst = np.diff(phase_unwrapped) * fs / (2.0 * np.pi)
    # Ignore edges (Hilbert edge effects)
    core = f_inst[2000:-2000]
    # Should be ~100 Hz (harmonic 2 of 50 Hz)
    assert abs(float(np.mean(core)) - 100.0) < 0.5, float(np.mean(core))
    # No discontinuities: max jump from 100 Hz is small
    assert float(np.max(np.abs(core - 100.0))) < 1.0


def test_write_wav_roundtrip(tmp_path):
    import soundfile as sf
    fs = 8000.0
    t = np.arange(4000) / fs
    sig = 0.5 * np.sin(2.0 * np.pi * 100.0 * t)
    p = tmp_path / "out.wav"
    write_wav(p, sig, fs, subtype="PCM_24")
    assert p.exists()
    back, fs_back = sf.read(str(p), dtype="float64")
    assert int(fs_back) == int(fs)
    assert len(back) == len(sig)
    # 24-bit quantisation is ~6e-8; tolerance 1e-5 is generous
    assert np.max(np.abs(back - sig)) < 1e-5


def test_invalid_params():
    tr = _const_trace(50.0, 5.0)
    with pytest.raises(ValueError):
        synthesize_enf_audio(tr, AudioSynthParams(fs_hz=500.0), duration_s=5.0)
    with pytest.raises(ValueError):
        synthesize_enf_audio(tr, AudioSynthParams(fs_hz=8000.0), duration_s=-1.0)
    with pytest.raises(ValueError):
        # bad harmonic k
        synthesize_enf_audio(tr, AudioSynthParams(
            fs_hz=8000.0, harmonics=[HarmonicSpec(0, -10.0)]), duration_s=2.0)
