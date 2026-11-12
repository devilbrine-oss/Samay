"""Tests for app.dsp.quality.compute_quality."""
from __future__ import annotations

import numpy as np
import pytest

from app.dsp.harmonics import HarmonicProduct
from app.dsp.quality import compute_quality
from app.physics.config import ExtractionConfig


# --------------------------------------------------------------------------- helpers
def _make_product(k, n, f0_mean=50.0, f0_std=0.005, snr=20.0,
                  valid_frac=0.9, seed=0):
    rng = np.random.default_rng(seed)
    t = np.arange(n, dtype=np.float64)
    f0 = f0_mean + f0_std * rng.standard_normal(n)
    valid = np.zeros(n, dtype=bool)
    n_valid = int(round(valid_frac * n))
    valid[:n_valid] = True
    f0 = np.where(valid, f0, np.nan)
    sigma = np.where(valid, 0.005, np.nan)
    snr_arr = np.where(valid, snr, np.nan)
    return HarmonicProduct(
        k=k, work_fs_hz=float(2.4 * k * 50.0),
        times_s=t,
        raw_freq_hz=f0 * k,
        freq0_hz=f0,
        sigma0_hz=sigma,
        snr_db=snr_arr,
        peak_sharpness=np.where(valid, 3.0, np.nan),
        peak_width_hz=np.where(valid, 0.05, np.nan),
        n_competing=np.zeros(n, dtype=np.int64),
        valid=valid,
        track_cost=np.zeros(n),
        narrowband=None,
        narrowband_fs_hz=None,
        spectral_entropy=np.where(valid, 0.6, np.nan),
    )


def _audio_stats(clip_ratio=0.0):
    return {"clipping_ratio": clip_ratio, "noise_floor_db": -70.0}


# --------------------------------------------------------------------------- happy path
def test_clean_strong_synthetic_is_usable():
    cfg = ExtractionConfig()
    prod = _make_product(2, n=240, f0_mean=50.01, f0_std=0.005, snr=25.0,
                         valid_frac=0.92, seed=1)
    q = compute_quality({2: prod}, None, _audio_stats(), 240.0, cfg)
    assert q["quality_class"] == "usable", q
    assert 2 in q["usable_harmonics"]
    assert q["enf_detected"] is True


def test_weak_snr_is_not_usable():
    cfg = ExtractionConfig()
    # -32 dB below the noise floor style => negative SNR
    prod = _make_product(2, n=240, snr=-32.0, valid_frac=0.5, seed=2)
    q = compute_quality({2: prod}, None, _audio_stats(), 240.0, cfg)
    assert q["quality_class"] != "usable"


def test_pure_noise_unusable():
    cfg = ExtractionConfig()
    # Simulate noise: no valid track
    n = 240
    t = np.arange(n, dtype=np.float64)
    prod = HarmonicProduct(
        k=2, work_fs_hz=240.0, times_s=t,
        raw_freq_hz=np.full(n, np.nan), freq0_hz=np.full(n, np.nan),
        sigma0_hz=np.full(n, np.nan), snr_db=np.full(n, np.nan),
        peak_sharpness=np.full(n, np.nan),
        peak_width_hz=np.full(n, np.nan),
        n_competing=np.zeros(n, dtype=np.int64),
        valid=np.zeros(n, dtype=bool),
        track_cost=np.zeros(n),
        narrowband=None, narrowband_fs_hz=None,
        spectral_entropy=np.full(n, np.nan),
    )
    q = compute_quality({2: prod}, None, _audio_stats(), 240.0, cfg)
    assert q["quality_class"] == "unusable"
    assert q["enf_detected"] is False
    assert "NO_USABLE_ENF" in q["reason_codes"]


def test_constant_tone_not_enf():
    """A 50 Hz 'fundamental' that does not wander must NOT be detected as ENF."""
    cfg = ExtractionConfig()
    n = 120  # 120 frames * 1 s = 120 s, well over the 60 s threshold
    t = np.arange(n, dtype=np.float64)
    f0 = np.full(n, 50.0)  # zero wander
    valid = np.ones(n, dtype=bool)
    prod = HarmonicProduct(
        k=2, work_fs_hz=240.0, times_s=t,
        raw_freq_hz=f0 * 2, freq0_hz=f0,
        sigma0_hz=np.full(n, 0.001), snr_db=np.full(n, 30.0),
        peak_sharpness=np.full(n, 3.0),
        peak_width_hz=np.full(n, 0.05),
        n_competing=np.zeros(n, dtype=np.int64),
        valid=valid, track_cost=np.zeros(n),
        narrowband=None, narrowband_fs_hz=None,
        spectral_entropy=np.full(n, 0.5),
    )
    q = compute_quality({2: prod}, None, _audio_stats(), 120.0, cfg)
    assert q["enf_detected"] is False
    assert any("time variation not trackable" in r for r in q["reasons"])


def test_short_duration_flagged():
    cfg = ExtractionConfig()
    prod = _make_product(2, n=240, f0_mean=50.01, snr=25.0, valid_frac=0.92, seed=3)
    q = compute_quality({2: prod}, None, _audio_stats(), duration_s=20.0, cfg=cfg)
    assert "SHORT_DURATION" in q["reason_codes"]


def test_harmonic_disagreement_flagged():
    """Two harmonics that disagree in >20% of frames → HARMONIC_DISAGREEMENT."""
    from app.dsp.fusion import fuse_harmonics
    cfg = ExtractionConfig()
    n = 100
    t = np.arange(n, dtype=np.float64)
    f0_2 = np.full(n, 50.0)
    f0_3 = np.full(n, 50.05)  # +50 mHz offset everywhere
    p2 = _make_product(2, n, seed=10)
    p3 = _make_product(3, n, seed=11)
    p2.times_s = t.copy()
    p3.times_s = t.copy()
    p2.freq0_hz = f0_2
    p3.freq0_hz = f0_3
    p2.valid = np.ones(n, dtype=bool)
    p3.valid = np.ones(n, dtype=bool)
    fusion = fuse_harmonics({2: p2, 3: p3}, cfg)
    q = compute_quality({2: p2, 3: p3}, fusion, _audio_stats(), 240.0, cfg)
    assert "HARMONIC_DISAGREEMENT" in q["reason_codes"]


def test_empty_products_returns_unusable():
    q = compute_quality({}, None, _audio_stats(), 240.0, ExtractionConfig())
    assert q["quality_class"] == "unusable"
    assert q["enf_detected"] is False
    assert "NO_USABLE_ENF" in q["reason_codes"]
    assert q["usable_harmonics"] == []


def test_high_clipping_reported_in_reasons():
    cfg = ExtractionConfig()
    prod = _make_product(2, n=240, f0_mean=50.01, snr=25.0, valid_frac=0.92, seed=4)
    q = compute_quality({2: prod}, None,
                        {"clipping_ratio": 0.05, "noise_floor_db": -70.0},
                        240.0, cfg)
    assert any("Clipping" in r for r in q["reasons"])
