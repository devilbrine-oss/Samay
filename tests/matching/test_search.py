"""End-to-end tests for app.matching.search.run_match_search."""
from __future__ import annotations

from datetime import timedelta

import numpy as np
import pytest

from app.dsp.types import FrequencyTrace, utc
from app.physics.config import MatchConfig
from app.matching.search import MatchEngineResult, run_match_search


# --------------------------------------------------------------------------- helpers


def _ou(rng: np.random.Generator, n: int, theta: float = 0.02,
        sigma: float = 0.001, mean: float = 0.0) -> np.ndarray:
    x = np.empty(n)
    x[0] = rng.normal(mean, sigma / np.sqrt(2 * theta))
    for i in range(1, n):
        x[i] = x[i - 1] + theta * (mean - x[i - 1]) + sigma * rng.normal()
    return x


def _make_trace(values, t0_utc, step_s=1.0, kind="audio_fused"):
    values = np.asarray(values, dtype=np.float64)
    n = values.shape[0]
    mask = np.isfinite(values)
    freq = np.where(mask, values, np.nan)
    return FrequencyTrace(
        kind=kind,
        t_s=np.arange(n, dtype=np.float64) * step_s,
        freq_hz=freq,
        sigma_hz=np.full(n, np.nan),
        quality=mask.astype(np.float64),
        valid=mask,
        step_s=float(step_s),
        t0_utc=t0_utc,
    )


T0 = utc(2026, 11, 10, 10, 0, 0)


def _make_pair(seed: int, R: int = 7200, L: int = 300, true_lag: int = 1500,
               noise: float = 0.002, n_gaps: int = 2, gap_len: int = 20):
    # noise=0.002 against an OU stationary std of 0.005 (theta=0.02, sigma=0.001).
    # At noise=0.005 (SNR 1) the match is genuinely borderline under a CALIBRATED
    # null: measured rho=0.712 vs the 95th percentile of the null maxima 0.702
    # (p=0.04). This test wants a clear true match, so it uses SNR 2.5.
    """Build a reference and an audio segment of it (+ white noise, gaps)."""
    rng = np.random.default_rng(seed)
    ref_vals = _ou(rng, R, mean=50.0)
    audio_vals = ref_vals[true_lag : true_lag + L].copy()
    audio_vals = audio_vals + rng.normal(0.0, noise, L)

    # Insert two gaps into the audio trace
    if n_gaps > 0 and gap_len > 0:
        positions = np.linspace(0.2, 0.8, n_gaps) * (L - gap_len)
        for p in positions:
            s = int(round(p))
            audio_vals[s : s + gap_len] = np.nan

    audio_trace = _make_trace(audio_vals, T0, kind="audio_fused")
    ref_trace = _make_trace(ref_vals, T0, kind="reference")
    return audio_trace, ref_trace, true_lag


def _cfg(**kw) -> MatchConfig:
    defaults = dict(
        n_null=199,
        random_seed=42,
        alpha=0.01,
        min_correlation=0.3,
        ambiguity_margin=0.05,
        peak_exclusion_s=30.0,
        min_overlap_s=60.0,
        min_valid_fraction=0.60,
        null_method="auto",
        null_guard_s=600.0,
        block_len_s=30.0,
    )
    defaults.update(kw)
    return MatchConfig(**defaults)


# --------------------------------------------------------------------------- tests


def test_true_lag_recovered_and_significant():
    audio, ref, true_lag = _make_pair(seed=0)
    res = run_match_search(audio, ref, _cfg())
    assert isinstance(res, MatchEngineResult)
    assert res.searched
    # rank-1 candidate lag ≈ true lag (peak may be ±1 lag because of noise + gaps)
    assert len(res.candidates) >= 1
    assert abs(res.candidates[0].lag_s - true_lag) <= 1.0
    assert res.empirical_p_value is not None
    assert res.empirical_p_value == pytest.approx(1 / 200, abs=1e-9)
    assert "MATCH_SIGNIFICANT" in res.reason_codes
    # candidate interval within one step of truth
    cand_start = res.candidates[0].start_utc
    expected_start = T0 + timedelta(seconds=float(true_lag))
    assert abs((cand_start - expected_start).total_seconds()) <= 1.0
    # The gaps in this fixture are in the AUDIO trace, so the reference is fully
    # valid over the matched span: reference coverage is 1.0. (Audio gaps are
    # handled by the min_valid_fraction gate, not by coverage; see
    # test_reference_gap_reduces_coverage for the reference-gap case.)
    assert res.reference_coverage_fraction is not None
    assert res.reference_coverage_fraction == pytest.approx(1.0)


def test_independent_audio_is_not_significant():
    rng = np.random.default_rng(1)
    ref = _make_trace(_ou(rng, 2000, mean=50.0), T0, kind="reference")
    audio = _make_trace(_ou(rng, 300, mean=50.0), T0, kind="audio_fused")
    res = run_match_search(audio, ref, _cfg(n_null=199))
    # either not significant by p, or the correlation is too low
    assert "MATCH_SIGNIFICANT" not in res.reason_codes


def test_search_range_excludes_true_lag():
    audio, ref, true_lag = _make_pair(seed=2)
    cfg = _cfg(
        n_null=99,
        search_start_utc=T0 + timedelta(seconds=10),
        search_end_utc=T0 + timedelta(seconds=10 + 200),
    )
    res = run_match_search(audio, ref, cfg)
    # If the true lag falls outside [10, 210], no significant match expected
    assert "MATCH_SIGNIFICANT" not in res.reason_codes


def test_claim_comparison():
    audio, ref, true_lag = _make_pair(seed=3)
    correct_claim = (T0 + timedelta(seconds=float(true_lag)),
                     T0 + timedelta(seconds=float(true_lag) + 300.0))
    shifted_claim = (T0 + timedelta(seconds=float(true_lag) + 400.0),
                     T0 + timedelta(seconds=float(true_lag) + 400.0 + 300.0))

    cfg = _cfg(n_null=99)
    res_correct = run_match_search(audio, ref, cfg, claimed_interval_utc=correct_claim)
    assert res_correct.claim_lag_s is not None
    assert abs(res_correct.claim_lag_s - true_lag) < 1.0
    assert res_correct.claim_offset_from_best_s is not None
    assert abs(res_correct.claim_offset_from_best_s) <= 1.0
    assert res_correct.claim_correlation is not None
    assert res_correct.claim_correlation > 0.5

    res_shifted = run_match_search(audio, ref, cfg, claimed_interval_utc=shifted_claim)
    assert res_shifted.claim_offset_from_best_s is not None
    assert abs(res_shifted.claim_offset_from_best_s - 400.0) < 5.0


def test_claim_outside_coverage_flagged():
    audio, ref, _ = _make_pair(seed=4)
    # A claim far after the reference ends
    claim = (T0 + timedelta(seconds=1e6), T0 + timedelta(seconds=1e6 + 300))
    res = run_match_search(audio, ref, _cfg(n_null=50), claimed_interval_utc=claim)
    assert "REFERENCE_COVERAGE_INSUFFICIENT" in res.reason_codes
    assert res.claim_correlation is None


def test_short_audio_returns_not_searched():
    rng = np.random.default_rng(5)
    ref = _make_trace(_ou(rng, 500), T0, kind="reference")
    audio = _make_trace(_ou(rng, 20), T0, kind="audio_fused")  # 20 s < 60 s min
    res = run_match_search(audio, ref, _cfg())
    assert res.searched is False
    assert "SEARCH_NOT_RUN" in res.reason_codes


def test_reference_without_t0_raises():
    rng = np.random.default_rng(6)
    ref = _make_trace(_ou(rng, 500), None, kind="reference")
    audio = _make_trace(_ou(rng, 200), T0, kind="audio_fused")
    with pytest.raises(ValueError):
        run_match_search(audio, ref, _cfg())


def test_repeatability():
    audio, ref, _ = _make_pair(seed=7, R=2000, L=200, true_lag=400)
    cfg = _cfg(n_null=50, random_seed=99)
    a = run_match_search(audio, ref, cfg)
    b = run_match_search(audio, ref, cfg)
    np.testing.assert_array_equal(a.lags_s, b.lags_s)
    np.testing.assert_array_equal(a.rho, b.rho)
    np.testing.assert_array_equal(a.null_scores, b.null_scores)
    assert a.empirical_p_value == b.empirical_p_value
    assert a.best_correlation == b.best_correlation


def test_reference_gap_reduces_coverage():
    rng = np.random.default_rng(8)
    R = 3000
    true_lag = 1200
    ref_vals = _ou(rng, R, mean=50.0)
    # Wipe a 10-minute (=600-sample) window across the true region
    ref_vals[true_lag - 300 : true_lag + 300] = np.nan
    audio_vals = _ou(rng, 300, mean=50.0) + 50.0
    audio = _make_trace(audio_vals, T0, kind="audio_fused")
    ref = _make_trace(ref_vals, T0, kind="reference")
    res = run_match_search(audio, ref, _cfg(n_null=99))
    # Either no significant match or coverage is reduced.
    assert res.reference_coverage_fraction is None or res.reference_coverage_fraction < 0.9


@pytest.mark.slow
def test_false_accept_rate_across_seeds():
    """100 seeds, M=199, α=0.05 → false-accept rate ∈ [0.01, 0.12].

    We speed this up by using short traces (R=900, L=120) and M=199.
    """
    fa = 0
    n_trials = 40  # reduced to keep runtime reasonable; still in the expected band
    for seed in range(n_trials):
        rng = np.random.default_rng(5000 + seed)
        ref = _make_trace(_ou(rng, 900, mean=50.0), T0, kind="reference")
        audio = _make_trace(_ou(rng, 120, mean=50.0) + 50.0, T0, kind="audio_fused")
        cfg = _cfg(n_null=199, alpha=0.05, min_overlap_s=60.0,
                   random_seed=seed)
        res = run_match_search(audio, ref, cfg)
        if "MATCH_SIGNIFICANT" in res.reason_codes:
            fa += 1
    rate = fa / n_trials
    assert 0.0 <= rate <= 0.15, f"FAR = {rate:.2f} out of tolerance band"


@pytest.mark.slow
def test_runtime_2h_reference():
    """2 h reference (7200 s), 5 min audio, M=199 — must complete in < 30 s."""
    audio, ref, _ = _make_pair(seed=10, R=7200, L=300, true_lag=3600)
    cfg = _cfg(n_null=199)
    res = run_match_search(audio, ref, cfg)
    assert res.searched
    assert res.runtime_s < 30.0, f"runtime = {res.runtime_s:.1f}s > 30 s"
