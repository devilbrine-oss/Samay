"""B4-Q tests for app/matching/trace_prepare.py. Deterministic, no I/O.

Uses a minimal local config (the five attributes named in the B4-Q spec) so
the tests do not couple to B3 MatchConfig defaults; production callers pass
the contract MatchConfig, which prepare_trace consumes structurally.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pytest

from app.dsp.types import FrequencyTrace
from app.matching.trace_prepare import PreparedTrace, prepare_trace


@dataclass
class _Cfg:
    step_s: float = 1.0
    nominal_hz: float = 50.0
    detrend: str = "none"
    detrend_window_s: float = 60.0
    standardize: bool = False


def _trace(freq, valid=None, step=1.0) -> FrequencyTrace:
    freq = np.asarray(freq, dtype=np.float64)
    n = freq.size
    valid = np.ones(n, dtype=bool) if valid is None else np.asarray(valid, dtype=bool)
    return FrequencyTrace(
        kind="reference", t_s=np.arange(n) * step + 0.5,
        freq_hz=np.where(valid, freq, np.nan),
        sigma_hz=np.full(n, np.nan), quality=np.where(valid, 1.0, 0.0),
        valid=valid, step_s=step, t0_utc=None, harmonic=1,
        data_kind="measured", meta={},
    )


def _signal(n=200):
    i = np.arange(n, dtype=np.float64)
    return 50.0 + 0.001 * i + 0.05 * np.sin(2 * np.pi * i / 50.0)


def test_detrend_none_is_deviation():
    f = _signal()
    p = prepare_trace(_trace(f), _Cfg(detrend="none"))
    assert isinstance(p, PreparedTrace)
    np.testing.assert_allclose(p.values, f - 50.0, atol=1e-12)
    assert p.mask.all() and p.n == 200 and not p.degenerate
    assert p.t_first_s == 0.5 and p.step_s == 1.0
    assert p.info["detrend"] == "none"


def test_detrend_mean():
    f = _signal()
    p = prepare_trace(_trace(f), _Cfg(detrend="mean"))
    x = f - 50.0
    np.testing.assert_allclose(p.values, x - x.mean(), atol=1e-12)
    assert p.info["mean"] == pytest.approx(0.0, abs=1e-12)


def test_detrend_linear_matches_reference_fit():
    f = _signal()
    p = prepare_trace(_trace(f), _Cfg(detrend="linear"))
    x = f - 50.0
    idx = np.arange(x.size, dtype=np.float64)
    expected = x - np.polyval(np.polyfit(idx, x, 1), idx)
    np.testing.assert_allclose(p.values, expected, atol=1e-10)
    # the ramp is gone: residual slope ~ 0
    assert abs(np.polyfit(idx, p.values, 1)[0]) < 1e-9


def test_detrend_moving_mean_with_gaps():
    n, W = 12, 4
    f = 50.0 + 0.01 * np.arange(n) + 0.02 * np.sin(np.arange(n))
    valid = np.ones(n, dtype=bool)
    valid[5:8] = False  # 3-sample gap
    p = prepare_trace(_trace(f, valid), _Cfg(detrend="moving_mean", detrend_window_s=4.0))
    x = f - 50.0
    left, right = (W - 1) // 2, W // 2
    expected = np.zeros(n)
    for i in range(n):  # reference loop mirrors the documented window convention
        lo, hi = max(0, i - left), min(n - 1, i + right)
        win = [x[j] for j in range(lo, hi + 1) if valid[j]]
        expected[i] = x[i] - (sum(win) / len(win)) if win else 0.0
    assert np.array_equal(p.mask, valid)  # valid points always contain themselves
    np.testing.assert_allclose(p.values[valid], expected[valid], atol=1e-12)
    np.testing.assert_array_equal(p.values[~valid], 0.0)
    assert p.info["detrend_window_samples"] == 4


def test_moving_mean_window_one_is_degenerate():
    p = prepare_trace(_trace(_signal(20)), _Cfg(detrend="moving_mean", detrend_window_s=1.0))
    np.testing.assert_array_equal(p.values, 0.0)
    assert p.degenerate


def test_standardize_unit_std():
    f = _signal()
    p = prepare_trace(_trace(f), _Cfg(detrend="none", standardize=True))
    assert p.info["standardize_applied"] is True
    assert float(p.values[p.mask].std(ddof=0)) == pytest.approx(1.0, rel=1e-12)
    assert p.info["std"] == pytest.approx(float((f - 50.0).std(ddof=0)), rel=1e-12)


def test_step_mismatch_raises():
    with pytest.raises(ValueError, match="resample first"):
        prepare_trace(_trace(_signal(10), step=2.0), _Cfg(step_s=1.0))


def test_nonuniform_ts_raises():
    tr = _trace(_signal(10))
    tr.t_s[5] += 0.4  # jitter beyond 1e-6*step
    with pytest.raises(ValueError, match="uniformly spaced"):
        prepare_trace(tr, _Cfg())
    tr2 = _trace(_signal(10))
    tr2.t_s[5:] += 1.0  # missing-row jump
    with pytest.raises(ValueError, match="valid=False"):
        prepare_trace(tr2, _Cfg())


def test_gaps_preserved_exactly():
    f = _signal(60)
    valid = np.ones(60, dtype=bool)
    valid[10:15] = False
    valid[40] = False
    for mode in ("none", "mean", "linear"):
        p = prepare_trace(_trace(f, valid), _Cfg(detrend=mode))
        assert np.array_equal(p.mask, valid)
        np.testing.assert_array_equal(p.values[~valid], 0.0)
        assert p.info["n_valid"] == 54
        assert p.info["valid_fraction"] == pytest.approx(54 / 60)


def test_degenerate_constant_trace():
    p = prepare_trace(_trace(np.full(30, 50.0)), _Cfg(detrend="mean"))
    assert p.degenerate
    p2 = prepare_trace(_trace(np.full(30, 50.02)), _Cfg(detrend="none", standardize=True))
    assert p2.degenerate and p2.info["standardize_applied"] is False


def test_empty_all_invalid_single_valid():
    p = prepare_trace(_trace(np.empty(0)), _Cfg())
    assert p.n == 0 and p.degenerate and p.t_first_s == 0.0
    assert p.values.shape == (0,) and p.info["valid_fraction"] == 0.0
    p2 = prepare_trace(_trace(np.full(5, 50.0), valid=np.zeros(5, dtype=bool)), _Cfg())
    assert p2.degenerate and not p2.mask.any()
    np.testing.assert_array_equal(p2.values, 0.0)
    v = np.zeros(5, dtype=bool); v[2] = True
    p3 = prepare_trace(_trace(np.full(5, 50.01), valid=v), _Cfg(detrend="linear"))
    assert p3.degenerate and p3.info["n_valid"] == 1


def test_input_not_mutated():
    tr = _trace(_signal(40))
    f0, v0, t0 = tr.freq_hz.copy(), tr.valid.copy(), tr.t_s.copy()
    prepare_trace(tr, _Cfg(detrend="linear", standardize=True))
    assert np.array_equal(np.isnan(tr.freq_hz), np.isnan(f0))
    finite = np.isfinite(f0)
    np.testing.assert_array_equal(tr.freq_hz[finite], f0[finite])
    np.testing.assert_array_equal(tr.valid, v0)
    np.testing.assert_array_equal(tr.t_s, t0)


def test_bad_detrend_mode_raises():
    with pytest.raises(ValueError, match="detrend"):
        prepare_trace(_trace(_signal(10)), _Cfg(detrend="quadratic"))
