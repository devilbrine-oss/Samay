"""Tests for app.dsp.tracking."""
from __future__ import annotations

import numpy as np
import pytest

from app.dsp.tracking import track_peak, track_viterbi


# --------------------------------------------------------------------------- viterbi basics
def test_viterbi_empty_input():
    f, c = track_viterbi(
        [], step_s=1.0, harmonic=2,
        jump_sigma_hz_per_s=0.01, jump_lambda=1.0,
    )
    assert f.size == 0
    assert c.size == 0


def test_viterbi_single_frame():
    f, c = track_viterbi(
        [[(100.0, 1.0)]], step_s=1.0, harmonic=1,
        jump_sigma_hz_per_s=0.01, jump_lambda=1.0,
    )
    assert f.shape == (1,)
    assert f[0] == 100.0


def test_viterbi_single_empty_frame():
    f, c = track_viterbi(
        [[]], step_s=1.0, harmonic=1,
        jump_sigma_hz_per_s=0.01, jump_lambda=1.0,
    )
    assert f.shape == (1,)
    assert np.isnan(f[0])


def test_viterbi_handles_empty_frames():
    cands = [
        [(100.0, 1.0)],
        [],
        [(100.01, 1.0)],
    ]
    f, c = track_viterbi(
        cands, step_s=1.0, harmonic=1,
        jump_sigma_hz_per_s=0.01, jump_lambda=1.0,
    )
    assert f.shape == (3,)
    assert np.isnan(f[1])
    assert np.isfinite(f[0]) and np.isfinite(f[2])


def test_viterbi_beats_track_peak_on_distractor():
    """Slowly varying weak track vs random-jumping strong interferer."""
    rng = np.random.default_rng(42)
    T = 200
    true_f = 200.0 + 0.005 * np.sin(2 * np.pi * np.arange(T) / 100.0)
    interferer_f = 200.0 + rng.uniform(-0.5, 0.5, T)

    cands = [
        [(float(true_f[t]), 0.5), (float(interferer_f[t]), 1.0)]
        for t in range(T)
    ]
    viterbi_f, _ = track_viterbi(
        cands, step_s=1.0, harmonic=2,
        jump_sigma_hz_per_s=0.01, jump_lambda=1.0,
    )
    peak_f, _ = track_peak(cands)

    err_v = float(np.sqrt(np.nanmean((viterbi_f - true_f) ** 2)))
    err_p = float(np.sqrt(np.nanmean((peak_f - true_f) ** 2)))

    assert err_v < err_p / 5.0, (
        f"viterbi rms={err_v:.4f}, peak rms={err_p:.4f}"
    )
    # Track should be near-perfect (< 1 mHz error)
    assert err_v < 0.005


def test_viterbi_fundamental_normalised_jump():
    """A 0.04 Hz jump at k=2 costs the same as a 0.02 Hz jump at k=1."""
    T = 5
    cands_k2 = [[(200.0 + i * 0.04, 1.0)] for i in range(T)]
    cands_k1 = [[(100.0 + i * 0.02, 1.0)] for i in range(T)]

    _, c_k2 = track_viterbi(
        cands_k2, step_s=1.0, harmonic=2,
        jump_sigma_hz_per_s=0.01, jump_lambda=1.0,
    )
    _, c_k1 = track_viterbi(
        cands_k1, step_s=1.0, harmonic=1,
        jump_sigma_hz_per_s=0.01, jump_lambda=1.0,
    )
    # Emission cost is 0 for all frames (single candidate) so total cost is
    # purely jump penalty → must be equal.
    assert np.isclose(float(np.sum(c_k2)), float(np.sum(c_k1)), atol=1e-9)


def test_viterbi_tie_breaks_to_lower_frequency():
    """Two equal-cost candidates at every frame → tracker picks the lower one."""
    T = 5
    cands = [[(100.0, 1.0), (100.5, 1.0)] for _ in range(T)]
    f, _ = track_viterbi(
        cands, step_s=1.0, harmonic=1,
        jump_sigma_hz_per_s=0.01, jump_lambda=1.0,
    )
    assert np.allclose(f, 100.0)


def test_viterbi_rejects_bad_params():
    with pytest.raises(ValueError):
        track_viterbi([], step_s=0.0, harmonic=2, jump_sigma_hz_per_s=0.01, jump_lambda=1.0)
    with pytest.raises(ValueError):
        track_viterbi([], step_s=1.0, harmonic=0, jump_sigma_hz_per_s=0.01, jump_lambda=1.0)
    with pytest.raises(ValueError):
        track_viterbi([], step_s=1.0, harmonic=2, jump_sigma_hz_per_s=0.0, jump_lambda=1.0)
    with pytest.raises(ValueError):
        track_viterbi([], step_s=1.0, harmonic=2, jump_sigma_hz_per_s=0.01, jump_lambda=-1.0)


# --------------------------------------------------------------------------- track_peak
def test_track_peak_picks_max_magnitude():
    cands = [
        [(100.0, 0.1), (100.2, 0.9)],
        [(100.1, 0.3), (100.3, 0.2)],
    ]
    f, c = track_peak(cands)
    assert np.allclose(f, [100.2, 100.1])
    assert c.shape == (2,)


def test_track_peak_empty_frame():
    cands = [[(100.0, 1.0)], [], [(100.01, 1.0)]]
    f, c = track_peak(cands)
    assert np.isnan(f[1])
    assert np.isfinite(f[0]) and np.isfinite(f[2])


def test_track_peak_empty_input():
    f, c = track_peak([])
    assert f.size == 0
    assert c.size == 0
