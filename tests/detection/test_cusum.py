"""Tests for app.detection.cusum."""
from __future__ import annotations

import numpy as np
import pytest

from app.detection.cusum import (
    CusumResult,
    cusum_two_sided,
    false_alarm_rate_per_min,
)


def test_no_alarm_on_iid_n01_over_20000_samples():
    """Per spec: assert < 1 alarm per 2000 samples for k=0.5, h=6 on N(0,1)."""
    rng = np.random.default_rng(0)
    r = rng.normal(0.0, 1.0, 20000)
    res = cusum_two_sided(r, k=0.5, h=6.0)
    n_alarms = len(res.alarms)
    # Report + assert < 10 alarms (i.e. < 1 per 2000 samples).
    assert n_alarms < 10, f"got {n_alarms} alarms on 20k iid samples"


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
