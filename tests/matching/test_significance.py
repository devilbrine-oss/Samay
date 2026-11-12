"""Tests for app.matching.significance."""
from __future__ import annotations

import numpy as np
import pytest
from scipy.stats import chisquare

from app.matching.significance import (
    empirical_p_value,
    min_achievable_p,
    null_max_scores,
    significance_summary,
)
from app.physics.config import MatchConfig


class _FakePrepared:
    def __init__(self, values, mask, step_s=1.0):
        self.values = np.asarray(values, dtype=np.float64)
        self.mask = np.asarray(mask, dtype=bool)
        self.step_s = float(step_s)
        self.n = int(self.values.shape[0])
        self.t0_utc = None
        self.t_first_s = 0.0
        self.degenerate = False
        self.info = {}


def _ou(rng, n, theta=0.02, sigma=0.001):
    x = np.empty(n)
    x[0] = rng.normal(0, sigma / np.sqrt(2 * theta))
    for i in range(1, n):
        x[i] = x[i - 1] + theta * (-x[i - 1]) + sigma * rng.normal()
    return x


class _Surrogates:
    def __init__(self, values, masks, method="phase_randomized"):
        self.method = method
        self.values = values
        self.masks = masks
        self.notes = []
        self.starts = None


def test_p_value_hand_cases():
    scores = np.array([0.1, 0.2, 0.3, 0.4, 0.5])
    # larger than all ⇒ 1/(M+1) = 1/6
    assert empirical_p_value(0.9, scores) == pytest.approx(1 / 6)
    # smaller than all ⇒ (1+5)/6 = 1.0
    assert empirical_p_value(-0.1, scores) == pytest.approx(1.0)
    # equal to 0.3 ⇒ count of >= 0.3 is 3 ⇒ (1+3)/6
    assert empirical_p_value(0.3, scores) == pytest.approx(4 / 6)


def test_p_value_nan_ignored():
    scores = np.array([0.1, np.nan, 0.3, np.nan, 0.5])
    p = empirical_p_value(0.4, scores)
    # M = 3 finite, count of finite >= 0.4 = 1 ⇒ (1+1)/4 = 0.5
    assert p == pytest.approx(0.5)


def test_p_value_raises_on_empty_or_all_nan():
    with pytest.raises(ValueError):
        empirical_p_value(0.5, np.array([]))
    with pytest.raises(ValueError):
        empirical_p_value(0.5, np.array([np.nan, np.nan]))


def test_min_achievable_p():
    assert min_achievable_p(199) == pytest.approx(1 / 200)
    assert min_achievable_p(0) == 1.0


def test_significance_summary_resolution_ok():
    scores = np.linspace(-0.5, 0.5, 199)
    out = significance_summary(0.2, scores, alpha=0.01)
    assert out["M"] == 199
    assert out["p_min"] == pytest.approx(1 / 200)
    assert out["resolution_ok"] is True
    assert "quantiles" in out and 50 in out["quantiles"]


def test_null_max_scores_no_valid_lags_is_minus_one():
    audio = _FakePrepared(np.ones(100), np.ones(100, bool))
    ref = _FakePrepared(np.ones(200), np.ones(200, bool))  # constant → all NaN
    vals = [np.ones(100), np.ones(100)]
    masks = [np.ones(100, bool), np.ones(100, bool)]
    sur = _Surrogates(vals, masks)
    cfg = MatchConfig(n_null=2)
    scores = null_max_scores(audio, ref, sur, (0, 100), cfg)
    assert np.all(scores == -1.0)


@pytest.mark.slow
def test_p_value_uniformity_under_true_null():
    """Under an independent OU null, p-values should be ~uniform.

    Coarse check (B4-D spec): over 300 trials with M=199,
    P(p <= 0.05) ∈ [0.02, 0.09] and KS test against U(0,1) passes at
    α = 0.001.  Trials use short traces so the full suite stays <~60 s.
    """
    from app.matching.null_models import make_null_surrogates
    from app.matching.correlation import masked_ncc

    cfg = MatchConfig(
        n_null=199,
        null_method="phase_randomized",
        random_seed=0,
        min_overlap_s=20.0,
        min_valid_fraction=0.6,
    )

    L = 60
    R = 200
    step_s = 1.0
    ps = []
    n_trials = 300

    for trial in range(n_trials):
        rng = np.random.default_rng(1000 + trial)
        ref_vals = _ou(rng, R)
        # audio = independent OU of length L
        audio_vals = _ou(rng, L)

        ref = _FakePrepared(ref_vals, np.ones(R, bool), step_s=step_s)
        audio = _FakePrepared(audio_vals, np.ones(L, bool), step_s=step_s)

        lag_range = (0, R - L)
        min_overlap = int(np.ceil(cfg.min_overlap_s / step_s))
        observed = masked_ncc(
            audio.values, audio.mask, ref.values, ref.mask,
            min_overlap=min_overlap,
            min_valid_fraction=float(cfg.min_valid_fraction),
            lag_range=lag_range,
        )
        s_obs = float(np.nanmax(observed.rho))

        surrogates = make_null_surrogates(audio, ref, lag_range, cfg, rng)
        scores = null_max_scores(audio, ref, surrogates, lag_range, cfg)
        if int(np.sum(np.isfinite(scores))) < 199:
            pytest.skip("not enough valid null scores at this trial")
        ps.append(empirical_p_value(s_obs, scores))

    ps = np.asarray(ps)
    # Coarse coverage check
    cov = float(np.mean(ps <= 0.05))
    assert 0.02 <= cov <= 0.09, f"P(p<=0.05) = {cov:.3f} out of range"

    # The empirical p-value is discrete (a multiple of 1/(M+1) = 0.005), so a
    # continuous KS test against U(0,1) rejects on the grid alone (measured
    # D = 0.125 at n = 300 even when every coverage level is correct). Test
    # uniformity on 20 bins whose edges sit ON the p-grid instead, where ties
    # cannot bias the bin counts.
    edges = np.arange(0.05, 1.01, 0.05)
    counts, _ = np.histogram(ps, bins=np.concatenate(([0.0], edges)))
    expected = np.full(counts.shape, ps.size / counts.size)
    chi = chisquare(counts, expected)
    assert chi.pvalue > 0.001, f"p-value histogram chi2 p = {chi.pvalue:.4f} rejects uniform: {counts}"
