"""Tests for app.dsp.harmonics.extract_harmonic."""
from __future__ import annotations

import numpy as np
import pytest

from app.dsp.harmonics import HarmonicProduct, extract_harmonic
from app.physics.config import ExtractionConfig


# --------------------------------------------------------------------------- helpers
def _simple_tone(fs: float, duration_s: float, f_hz: float, amp: float = 0.9) -> np.ndarray:
    n = int(fs * duration_s)
    t = np.arange(n) / fs
    return amp * np.cos(2 * np.pi * f_hz * t)


def _ou_wander_tone(fs, duration_s, f_centre_hz, f_std_hz, tau_s, seed, amp=0.9):
    rng = np.random.default_rng(seed)
    n = int(fs * duration_s)
    dt = 1.0 / fs
    theta = 1.0 / tau_s
    sigma = f_std_hz * np.sqrt(2.0 * theta)
    df = np.zeros(n)
    noise = rng.standard_normal(max(n - 1, 1))
    for i in range(1, n):
        df[i] = df[i - 1] - theta * df[i - 1] * dt + sigma * np.sqrt(dt) * noise[i - 1]
    f_inst = f_centre_hz + df
    phase = np.cumsum(2.0 * np.pi * f_inst * dt)
    return amp * np.cos(phase)


# --------------------------------------------------------------------------- basic shape
def test_extract_returns_harmonic_product():
    fs = 8000.0
    x = _simple_tone(fs, 30.0, f_hz=200.0, amp=0.9)
    cfg = ExtractionConfig()
    prod = extract_harmonic(x, fs, k=4, cfg=cfg)
    assert isinstance(prod, HarmonicProduct)
    assert prod.k == 4
    assert prod.work_fs_hz > 0
    n = prod.times_s.size
    assert prod.raw_freq_hz.shape == (n,)
    assert prod.freq0_hz.shape == (n,)
    assert prod.valid.shape == (n,)


def test_extract_raises_for_low_fs():
    fs = 200.0
    x = np.zeros(int(fs * 5.0))
    cfg = ExtractionConfig()
    # k=4 → band_hi = 201 Hz → 2.2*201 = 442.2 Hz; fs=200 too low
    with pytest.raises(ValueError, match="too low for harmonic"):
        extract_harmonic(x, fs, k=4, cfg=cfg)


def test_extract_returns_empty_for_short_clip():
    fs = 8000.0
    cfg = ExtractionConfig()
    x = np.zeros(int(fs * 1.0))  # 1 s < window_s=16 s
    prod = extract_harmonic(x, fs, k=2, cfg=cfg)
    assert prod.times_s.size == 0
    assert prod.raw_freq_hz.size == 0


# --------------------------------------------------------------------------- quality on a wander tone
def test_extract_finds_ou_wander_frequency():
    fs = 8000.0
    cfg = ExtractionConfig()
    # OU-modulated 200 Hz tone (k=4 harmonic)
    x = _ou_wander_tone(fs, duration_s=120.0, f_centre_hz=200.05,
                        f_std_hz=0.01, tau_s=30.0, seed=7)
    prod = extract_harmonic(x, fs, k=4, cfg=cfg)
    valid = prod.valid
    assert valid.sum() > 0
    med = float(np.nanmedian(prod.freq0_hz[valid]))
    # fundamental-equiv should be ≈ 50.0125 Hz
    assert abs(med - 200.05 / 4) < 0.01, f"got {med:.5f}"


def test_extract_constant_tone_has_low_f0_std():
    """A pure 200 Hz tone (no wander) should give a tiny freq0 std."""
    fs = 8000.0
    cfg = ExtractionConfig()
    x = _simple_tone(fs, duration_s=120.0, f_hz=200.0, amp=0.9)
    prod = extract_harmonic(x, fs, k=4, cfg=cfg)
    valid = prod.valid
    f0_valid = prod.freq0_hz[valid]
    f0_valid = f0_valid[np.isfinite(f0_valid)]
    assert f0_valid.size > 0
    std_hz = float(np.std(f0_valid))
    assert std_hz < 1e-3, f"std={std_hz * 1e3:.3f} mHz"


def test_extract_skips_edge_frames():
    fs = 8000.0
    cfg = ExtractionConfig()
    x = _simple_tone(fs, duration_s=60.0, f_hz=200.0, amp=0.9)
    prod = extract_harmonic(x, fs, k=4, cfg=cfg)
    # First/last frames should be invalid (inside filter-settle margins)
    assert not prod.valid[0]
    assert not prod.valid[-1]


# --------------------------------------------------------------------------- edge / degenerate
def test_extract_rejects_2d_input():
    cfg = ExtractionConfig()
    with pytest.raises(ValueError):
        extract_harmonic(np.zeros((100, 100)), 8000.0, 4, cfg)


def test_extract_rejects_too_few_samples():
    cfg = ExtractionConfig()
    with pytest.raises(ValueError):
        extract_harmonic(np.zeros(1), 8000.0, 4, cfg)
