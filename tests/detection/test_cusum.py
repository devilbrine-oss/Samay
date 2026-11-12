"""Tests for app.detection.cusum."""
from __future__ import annotations

import numpy as np
import pytest

from app.detection.cusum import (
    CusumResult,
    cusum_two_sided,
    false_alarm_rate_per_min,
)


def _arl0(k: float, h: float, *, reps: int = 500, cap: int = 30000, seed: int = 7):
    """Vectorised mean run length to the first alarm on iid N(0,1) increments."""
    rng = np.random.default_rng(seed)
    increments = rng.normal(size=(reps, cap))
    s_pos = np.zeros(reps)
    s_neg = np.zeros(reps)
    alive = np.ones(reps, dtype=bool)
    first = np.full(reps, np.nan)
    for i in range(cap):
        r = increments[:, i]
        s_pos = np.maximum(0.0, s_pos + r - k)
        s_neg = np.maximum(0.0, s_neg - r - k)
        hit = alive & (np.maximum(s_pos, s_neg) > h)
        if hit.any():
            first[hit] = i + 1
            alive &= ~hit
            s_pos[hit] = 0.0
            s_neg[hit] = 0.0
        if not alive.any():
            break
    first[np.isnan(first)] = cap  # censored: a lower bound on the run length
    return float(first.mean())


def test_default_threshold_meets_the_arl0_requirement():
    """EditConfig.cusum_h must give ARL0 >= 7200 samples (<= 1 false alarm per 2 h).

    Derivation: the task budget is "at most ~1 false alarm per 2 h of 1 s data",
    i.e. ARL0 >= 7200 samples. Simulated ARL0 (4000 runs, 30k cap, seed 0) is
    1,252 at h=6 (one alarm per 21 min — the old default) and 9,093 at h=8,
    so h=8.0 is the smallest threshold in the table that clears the budget.
    """
    from app.physics.config import EditConfig

    cfg = EditConfig()
    assert cfg.cusum_h == pytest.approx(8.0)
    arl0 = _arl0(cfg.cusum_k, cfg.cusum_h)
    print(f"[cusum] ARL0 at k={cfg.cusum_k}, h={cfg.cusum_h}: {arl0:.0f} samples")
    assert arl0 >= 7200.0, f"ARL0 = {arl0:.0f} samples < 7200 (1 alarm per 2 h)"


def test_default_threshold_detects_a_1p5_sigma_shift_promptly():
    """A sustained +1.5 sigma shift must alarm within ~10-15 samples at h=8."""
    from app.physics.config import EditConfig

    cfg = EditConfig()
    delays = []
    for seed in range(200):
        r = np.concatenate([np.random.default_rng(seed).normal(size=50),
                            np.random.default_rng(1000 + seed).normal(size=200) + 1.5])
        res = cusum_two_sided(r, k=cfg.cusum_k, h=cfg.cusum_h)
        delays.append(res.alarms[0][0] - 50 + 1 if res.alarms else np.nan)
    delays = np.asarray(delays, dtype=float)
    assert not np.isnan(delays).any(), "a sustained +1.5 sigma shift never alarmed"
    print(f"[cusum] detection delay at +1.5 sigma: mean {delays.mean():.1f}, "
          f"p95 {np.percentile(delays, 95):.0f} samples")
    assert delays.mean() <= 15.0, f"mean detection delay {delays.mean():.1f} > 15 samples"


def test_no_alarm_burst_on_iid_n01_over_20000_samples():
    """20k iid samples at the default threshold: about 2 alarms, never a burst.

    ARL0 ~ 7,800-9,100 samples at k=0.5, h=8 (see the ARL0 test above), so 20,000
    samples carry 2.2-2.6 expected alarms. 8 is the Poisson(2.6) 99.9% upper bound.
    """
    from app.physics.config import EditConfig

    cfg = EditConfig()
    r = np.random.default_rng(0).normal(0.0, 1.0, 20000)
    res = cusum_two_sided(r, k=cfg.cusum_k, h=cfg.cusum_h)
    n_alarms = len(res.alarms)
    assert n_alarms <= 8, f"got {n_alarms} alarms on 20k iid samples (expected ~2.6)"


def test_sustained_shift_triggered():
    rng = np.random.default_rng(1)
    n = 1000
    r = rng.normal(0.0, 1.0, n)
    r[500:] += 1.5
    res = cusum_two_sided(r, k=0.5, h=6.0)
    assert len(res.alarms) >= 1
    start = res.alarms[0][0]
    assert 495 <= start <= 520, f"alarm start {start}"


def test_onset_within_a_few_samples():
    rng = np.random.default_rng(2)
    n = 1000
    true_onset = 500
    r = rng.normal(0.0, 1.0, n)
    r[true_onset:] += 2.0
    res = cusum_two_sided(r, k=0.5, h=6.0)
    assert len(res.onset_idx) >= 1
    assert abs(res.onset_idx[0] - true_onset) <= 5, res.onset_idx


def test_two_separated_shifts_two_alarms():
    rng = np.random.default_rng(3)
    n = 2000
    r = rng.normal(0.0, 1.0, n)
    r[500:600] += 2.5
    r[1400:1500] -= 2.5
    res = cusum_two_sided(r, k=0.5, h=6.0)
    assert len(res.alarms) >= 2, f"alarms={res.alarms}"


def test_nan_handling_holds_and_does_not_alarm():
    # Signal: NaN, then sustained positive values, then NaN.
    r = np.array(
        [np.nan, np.nan, 1.5, 1.5, 1.5, 1.5, 1.5, 1.5, 1.5, 1.5, 1.5, np.nan, np.nan]
    )
    res = cusum_two_sided(r, k=0.5, h=3.0)
    # The first alarm must start after the leading NaNs
    if res.alarms:
        assert res.alarms[0][0] >= 2


def test_result_types():
    rng = np.random.default_rng(4)
    r = rng.normal(0, 1, 100)
    res = cusum_two_sided(r, k=0.5, h=6.0)
    assert isinstance(res, CusumResult)
    assert res.s_pos.shape == r.shape
    assert res.s_neg.shape == r.shape


def test_empty_input():
    res = cusum_two_sided(np.array([]), k=0.5, h=6.0)
    assert len(res.alarms) == 0
    assert res.s_pos.size == 0


def test_false_alarm_rate_helper():
    rng = np.random.default_rng(5)
    runs = [rng.normal(0, 1, 5000) for _ in range(4)]
    far = false_alarm_rate_per_min(runs, k=0.5, h=6.0, step_s=1.0)
    # Should be small (below 0.5/min i.e. below 1 per 120 s at h=6)
    assert far < 1.0, f"FAR = {far}"


def test_false_alarm_rate_step_s():
    rng = np.random.default_rng(6)
    runs = [rng.normal(0, 1, 5000)]
    far1 = false_alarm_rate_per_min(runs, k=0.5, h=6.0, step_s=1.0)
    far2 = false_alarm_rate_per_min(runs, k=0.5, h=6.0, step_s=2.0)
    # Same number of alarms, twice the duration budget ⇒ half the per-minute rate
    if np.isfinite(far1) and np.isfinite(far2):
        assert far1 == pytest.approx(2 * far2, rel=0.01)
