"""Tests for app.dsp.fusion.fuse_harmonics."""
from __future__ import annotations

from dataclasses import fields

import numpy as np
import pytest

from app.dsp.fusion import FusionResult, fuse_harmonics
from app.dsp.harmonics import HarmonicProduct
from app.physics.config import ExtractionConfig


# --------------------------------------------------------------------------- helpers
def _make_product(k: int, times_s: np.ndarray, f0: np.ndarray,
                  sigma0: np.ndarray, snr_db: np.ndarray,
                  valid: np.ndarray | None = None) -> HarmonicProduct:
    n = times_s.size
    if valid is None:
        valid = np.isfinite(f0)
    return HarmonicProduct(
        k=k,
        work_fs_hz=float(2.4 * k * 50.0),
        times_s=times_s,
        raw_freq_hz=f0 * k,
        freq0_hz=f0,
        sigma0_hz=sigma0,
        snr_db=snr_db,
        peak_sharpness=np.ones(n),
        peak_width_hz=np.full(n, 0.1),
        n_competing=np.zeros(n, dtype=np.int64),
        valid=valid,
        track_cost=np.zeros(n),
        narrowband=None,
        narrowband_fs_hz=None,
        spectral_entropy=np.full(n, 0.5),
    )


def _grid(n, step=1.0):
    return np.arange(n, dtype=np.float64) * step


# --------------------------------------------------------------------------- inverse variance
def test_inverse_variance_fuses_two_harmonics():
    n = 100
    t = _grid(n)
    truth = 50.0 + 0.01 * np.sin(np.arange(n) * 0.1)

    p2 = _make_product(
        2, t, truth + 0.002 * np.random.default_rng(1).standard_normal(n),
        sigma0=np.full(n, 0.005), snr_db=np.full(n, 20.0),
    )
    p3 = _make_product(
        3, t, truth + 0.002 * np.random.default_rng(2).standard_normal(n),
        sigma0=np.full(n, 0.005), snr_db=np.full(n, 20.0),
    )

    cfg = ExtractionConfig()
    cfg.fusion_method = "inverse_variance"
    fusion = fuse_harmonics({2: p2, 3: p3}, cfg)

    assert isinstance(fusion, FusionResult)
    assert fusion.n_used[0] == 2
    # fusion weights sum to 1 where used
    w_sum = fusion.weights[2] + fusion.weights[3]
    used = fusion.n_used > 0
    assert np.allclose(w_sum[used], 1.0)
    # fused error should be no worse than the *better* individual by > 20%
    err_fused = np.sqrt(np.nanmean((fusion.freq0_hz - truth) ** 2))
    err_2 = np.sqrt(np.nanmean((p2.freq0_hz - truth) ** 2))
    err_3 = np.sqrt(np.nanmean((p3.freq0_hz - truth) ** 2))
    best_individual = min(err_2, err_3)
    assert err_fused <= 1.2 * best_individual


def test_inverse_variance_fused_sigma_formula():
    n = 50
    t = _grid(n)
    truth = np.full(n, 50.0)
    sigma = 0.005
    p2 = _make_product(2, t, truth.copy(), sigma0=np.full(n, sigma),
                       snr_db=np.full(n, 20.0))
    p3 = _make_product(3, t, truth.copy(), sigma0=np.full(n, sigma),
                       snr_db=np.full(n, 20.0))
    cfg = ExtractionConfig()
    cfg.fusion_method = "inverse_variance"
    fusion = fuse_harmonics({2: p2, 3: p3}, cfg)
    # For two harmonics with equal σ: 1/sqrt(2/σ²) = σ/sqrt(2)
    expected = sigma / np.sqrt(2.0)
    assert np.allclose(fusion.sigma0_hz[fusion.valid], expected, rtol=1e-6)


# --------------------------------------------------------------------------- disagreement
def test_disagreement_flagged_and_invalidated():
    n = 100
    t = _grid(n)
    truth = np.full(n, 50.0)
    f0_p2 = truth.copy()
    f0_p3 = truth.copy()
    # Inject +0.05 Hz offset on 30 frames of harmonic 3
    f0_p3[20:50] += 0.05

    p2 = _make_product(2, t, f0_p2, sigma0=np.full(n, 0.005), snr_db=np.full(n, 20.0))
    p3 = _make_product(3, t, f0_p3, sigma0=np.full(n, 0.005), snr_db=np.full(n, 20.0))
    cfg = ExtractionConfig()  # default tol = 0.02 Hz
    cfg.fusion_method = "inverse_variance"
    fusion = fuse_harmonics({2: p2, 3: p3}, cfg)

    assert fusion.disagreement_mask[20:50].all()
    assert not fusion.valid[20:50].any()
    assert np.all(np.isnan(fusion.freq0_hz[20:50]))


# --------------------------------------------------------------------------- single harmonic
def test_single_harmonic_fallback():
    n = 40
    t = _grid(n)
    f0 = 50.0 + 0.02 * np.sin(np.arange(n))
    p2 = _make_product(2, t, f0, sigma0=np.full(n, 0.005), snr_db=np.full(n, 20.0))
    cfg = ExtractionConfig()
    fusion = fuse_harmonics({2: p2}, cfg)
    assert np.all(fusion.n_used == 1)
    assert np.allclose(fusion.freq0_hz[fusion.valid], f0[fusion.valid])


# --------------------------------------------------------------------------- error cases
def test_empty_products_raises():
    with pytest.raises(ValueError):
        fuse_harmonics({}, ExtractionConfig())


def test_mismatched_frame_grid_raises():
    t1 = np.arange(10, dtype=np.float64)
    t2 = np.arange(10, dtype=np.float64) + 0.5
    p2 = _make_product(2, t1, np.full(10, 50.0), np.full(10, 0.005), np.full(10, 20.0))
    p3 = _make_product(3, t2, np.full(10, 50.0), np.full(10, 0.005), np.full(10, 20.0))
    with pytest.raises(ValueError):
        fuse_harmonics({2: p2, 3: p3}, ExtractionConfig())


# --------------------------------------------------------------------------- quality / unweighted
def test_quality_weighted_prefers_higher_snr():
    n = 20
    t = _grid(n)
    truth = np.full(n, 50.0)
    # p2: SNR 20 dB; p3: SNR 40 dB — same σ. quality_weighted should give
    # higher weight to p3.
    p2 = _make_product(2, t, truth + 0.01, sigma0=np.full(n, 0.005), snr_db=np.full(n, 20.0))
    p3 = _make_product(3, t, truth, sigma0=np.full(n, 0.005), snr_db=np.full(n, 40.0))
    cfg = ExtractionConfig()
    cfg.fusion_method = "quality_weighted"
    fusion = fuse_harmonics({2: p2, 3: p3}, cfg)
    assert fusion.weights[3][0] > fusion.weights[2][0]


def test_unweighted_ignores_sigma():
    n = 20
    t = _grid(n)
    truth = np.full(n, 50.0)
    p2 = _make_product(2, t, truth + 0.01, sigma0=np.full(n, 0.001), snr_db=np.full(n, 30.0))
    p3 = _make_product(3, t, truth, sigma0=np.full(n, 0.1), snr_db=np.full(n, 10.0))
    cfg = ExtractionConfig()
    cfg.fusion_method = "unweighted"
    fusion = fuse_harmonics({2: p2, 3: p3}, cfg)
    # Equal weights → mean of the two
    expected = 0.5 * (truth + 0.01) + 0.5 * truth
    assert np.allclose(fusion.freq0_hz, expected)
