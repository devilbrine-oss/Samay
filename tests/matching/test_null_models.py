"""Tests for app.matching.null_models."""
from __future__ import annotations

import numpy as np
import pytest

from app.matching.null_models import make_null_surrogates
from app.physics.config import MatchConfig


class _FakePrepared:
    """Lightweight stand-in for PreparedTrace."""

    def __init__(self, values: np.ndarray, mask: np.ndarray, step_s: float = 1.0):
        self.values = np.asarray(values, dtype=np.float64)
        self.mask = np.asarray(mask, dtype=bool)
        self.step_s = float(step_s)
        self.n = int(self.values.shape[0])
        self.t0_utc = None
        self.t_first_s = 0.0
        self.degenerate = False
        self.info = {}


def _ar_series(rng: np.random.Generator, n: int, phi: float = 0.9) -> np.ndarray:
    """AR(1) so autocorrelation is definitely non-zero."""
    x = np.empty(n)
    x[0] = rng.normal()
    for i in range(1, n):
        x[i] = phi * x[i - 1] + rng.normal() * np.sqrt(1 - phi * phi)
    return x


def test_phase_randomized_preserves_autocorrelation_and_spectrum():
    rng = np.random.default_rng(0)
    n = 400
    x = _ar_series(rng, n, phi=0.85)
    audio = _FakePrepared(x, np.ones(n, dtype=bool))
    ref = _FakePrepared(rng.normal(size=2000), np.ones(2000, dtype=bool))
    cfg = MatchConfig(n_null=3, null_method="phase_randomized")

    surrogates = make_null_surrogates(audio, ref, (0, 500), cfg, np.random.default_rng(0))
    assert surrogates.method == "phase_randomized"
    assert len(surrogates.values) == 3
    # The surrogate randomises the phases of the trend-removed trace and adds the
    # trend back (see app.matching.null_models for the calibration measurements:
    # randomising the whole trace makes the null systematically too weak for a
    # trend-dominated clip, P(p<=0.05) = 0.16 under a true null).
    idx = np.arange(n, dtype=np.float64)
    design = np.column_stack((idx, np.ones_like(idx)))
    coef, *_ = np.linalg.lstsq(design, x, rcond=None)
    trend = coef[0] * idx + coef[1]
    residual = x - trend
    for v, m in zip(surrogates.values, surrogates.masks):
        assert v.shape == (n,)
        assert m.all()
        # the trace's own trend survives the randomisation (the randomised
        # residual adds its own small slope, so this is a magnitude check, not an
        # exact one: randomising the whole trace loses the trend entirely)
        vcoef, *_ = np.linalg.lstsq(design, v, rcond=None)
        assert np.sign(vcoef[0]) == np.sign(coef[0])
        assert abs(vcoef[0] - coef[0]) < abs(coef[0])
        # amplitude spectrum of the RANDOMISED part is preserved (up to global scale)
        orig_amp = np.abs(np.fft.rfft(residual))
        new_amp = np.abs(np.fft.rfft(v - trend))
        scale = new_amp[1:].sum() / orig_amp[1:].sum()
        rel = np.max(np.abs(new_amp - scale * orig_amp)) / np.max(orig_amp)
        assert rel < 1e-9
        # lag-5 autocorrelation matches within 0.1
        a = np.corrcoef(x[:-5], x[5:])[0, 1]
        b = np.corrcoef(v[:-5], v[5:])[0, 1]
        assert abs(a - b) < 0.1


def test_auto_falls_back_to_phase_randomized_when_search_is_whole_reference():
    rng = np.random.default_rng(1)
    n_audio, n_ref = 100, 200
    audio = _FakePrepared(rng.normal(size=n_audio), np.ones(n_audio, bool))
    ref = _FakePrepared(rng.normal(size=n_ref), np.ones(n_ref, bool))
    cfg = MatchConfig(n_null=2, null_method="auto", null_guard_s=10.0)
    surrogates = make_null_surrogates(audio, ref, (0, n_ref - n_audio), cfg, rng)
    assert surrogates.method == "phase_randomized"


def test_auto_picks_segment_when_search_is_small_part_of_long_reference():
    rng = np.random.default_rng(2)
    n_audio, n_ref = 100, 1000
    audio = _FakePrepared(rng.normal(size=n_audio), np.ones(n_audio, bool))
    ref = _FakePrepared(rng.normal(size=n_ref), np.ones(n_ref, bool))
    cfg = MatchConfig(n_null=2, null_method="auto", null_guard_s=10.0)
    # Search in the middle: lag range [300, 400] leaves room on both sides.
    surrogates = make_null_surrogates(audio, ref, (300, 400), cfg, rng)
    assert surrogates.method == "segment"
    assert surrogates.starts is not None
    assert len(surrogates.starts) == 2
    # windows must not intersect [300 - guard, 400 + L + guard]
    guard = int(np.ceil(cfg.null_guard_s / audio.step_s))
    lo_ex, hi_ex = 300 - guard, 400 + n_audio - 1 + guard
    for s in surrogates.starts:
        e = s + n_audio - 1
        assert e < lo_ex or s > hi_ex


def test_segment_masks_are_audio_and_AND_ref_valid():
    rng = np.random.default_rng(3)
    n_audio, n_ref = 50, 400
    audio_mask = np.ones(n_audio, dtype=bool)
    audio_mask[10:15] = False
    ref_mask = np.ones(n_ref, dtype=bool)
    ref_mask[0:20] = False  # first range invalid
    ref_mask[380:] = False  # end invalid
    audio = _FakePrepared(rng.normal(size=n_audio), audio_mask)
    ref = _FakePrepared(rng.normal(size=n_ref), ref_mask)
    cfg = MatchConfig(n_null=1, null_method="segment", null_guard_s=0.0)
    surrogates = make_null_surrogates(audio, ref, (100, 150), cfg, rng)
    assert surrogates.method == "segment"
    for m in surrogates.masks:
        # Where the audio mask is False, the surrogate mask must also be False.
        assert np.all(m[~audio_mask] == False)  # noqa: E712


def test_segment_returns_empty_when_no_allowed_window():
    rng = np.random.default_rng(4)
    n_audio, n_ref = 90, 100
    audio = _FakePrepared(rng.normal(size=n_audio), np.ones(n_audio, bool))
    ref = _FakePrepared(rng.normal(size=n_ref), np.ones(n_ref, bool))
    cfg = MatchConfig(n_null=3, null_method="segment", null_guard_s=0.0)
    surrogates = make_null_surrogates(audio, ref, (0, n_ref - n_audio), cfg, rng)
    assert surrogates.method == "segment"
    assert len(surrogates.values) == 0


def test_block_shuffle_permutes_and_keeps_mask():
    rng = np.random.default_rng(5)
    n = 200
    audio_mask = np.ones(n, bool)
    audio_mask[::13] = False  # sprinkle invalid
    audio = _FakePrepared(rng.normal(size=n), audio_mask)
    ref = _FakePrepared(rng.normal(size=500), np.ones(500, bool))
    cfg = MatchConfig(n_null=4, null_method="block_shuffle", block_len_s=20.0)
    surrogates = make_null_surrogates(audio, ref, (0, 300), cfg, np.random.default_rng(0))
    assert surrogates.method == "block_shuffle"
    assert len(surrogates.values) == 4
    for v, m in zip(surrogates.values, surrogates.masks):
        assert v.shape == (n,)
        np.testing.assert_array_equal(m, audio_mask)
        # invalid positions are zero
        assert np.all(v[~audio_mask] == 0.0)


def test_phase_randomized_deterministic_per_seed():
    rng = np.random.default_rng(6)
    n = 100
    audio = _FakePrepared(rng.normal(size=n), np.ones(n, bool))
    ref = _FakePrepared(rng.normal(size=300), np.ones(300, bool))
    cfg = MatchConfig(n_null=2, null_method="phase_randomized")

    a = make_null_surrogates(audio, ref, (0, 200), cfg, np.random.default_rng(123))
    b = make_null_surrogates(audio, ref, (0, 200), cfg, np.random.default_rng(123))
    for va, vb in zip(a.values, b.values):
        np.testing.assert_array_equal(va, vb)

    c = make_null_surrogates(audio, ref, (0, 200), cfg, np.random.default_rng(124))
    assert not np.allclose(a.values[0], c.values[0])


def test_surrogates_are_not_sample_shuffled():
    """Sanity: lag-1 autocorrelation of surrogates is NOT ≈ 0 for AR input."""
    rng = np.random.default_rng(7)
    n = 400
    x = _ar_series(rng, n, phi=0.9)
    audio = _FakePrepared(x, np.ones(n, bool))
    ref = _FakePrepared(rng.normal(size=2000), np.ones(2000, bool))
    cfg = MatchConfig(n_null=3, null_method="phase_randomized")
    surrogates = make_null_surrogates(audio, ref, (0, 500), cfg, np.random.default_rng(0))
    a = np.corrcoef(x[:-1], x[1:])[0, 1]
    for v in surrogates.values:
        b = np.corrcoef(v[:-1], v[1:])[0, 1]
        assert abs(a - b) < 0.15
        assert abs(b) > 0.5
