"""Tests for app.synthetic.edits."""
from __future__ import annotations

import numpy as np
import pytest

from app.synthetic.edits import (apply_cut, apply_insert, apply_speed_change,
                                 apply_splice)


def _sine(fs: float, freq: float, duration_s: float) -> np.ndarray:
    t = np.arange(int(round(duration_s * fs))) / fs
    return np.cos(2.0 * np.pi * freq * t)


def _measure_phase_at(y: np.ndarray, fs: float, freq_hz: float,
                     i_start: int, i_end: int, i_origin: int) -> float:
    """Quadrature phase over a WHOLE number of periods.

    A window that is not an integer number of periods leaks into the quadrature
    channels and fakes a phase shift of order 0.05 rad (measured), which is the
    same size as the effect under test. Trimming to whole periods removes it.
    """
    period = fs / freq_hz
    n_periods = int((i_end - i_start) / period)
    if n_periods < 1:
        raise ValueError("window shorter than one period")
    i_end = i_start + int(round(n_periods * period))
    i_t = np.arange(i_start, i_end)
    t = (i_t - i_origin) / fs
    window = y[i_start:i_end]
    c = float(np.sum(window * np.cos(2.0 * np.pi * freq_hz * t)))
    s = float(np.sum(window * np.sin(2.0 * np.pi * freq_hz * t)))
    return float(np.arctan2(-s, c))


def _wrap(x: float) -> float:
    return (x + np.pi) % (2 * np.pi) - np.pi


def test_cut_length_and_truth():
    fs = 8000.0
    x = _sine(fs, 100.0, 5.0)
    y, truth = apply_cut(x, fs, 1.0, 1.1)
    assert truth.type == "cut"
    assert abs(truth.params["removed_s"] - 0.1) < 1e-9
    assert truth.t_start_s == truth.t_end_s == pytest.approx(1.0, abs=1e-9)
    expected_len = len(x) - int(round(0.1 * fs))
    assert len(y) == expected_len


def test_cut_phase_discontinuity():
    # Cut length = 0.5 period of 100 Hz (40 samples at 8kHz) -> phase jump ~pi
    fs = 8000.0
    x = _sine(fs, 100.0, 3.0)
    i0 = int(1.0 * fs)
    i1 = i0 + 40  # 40 samples = 0.5 period at 100 Hz
    y, _ = apply_cut(x, fs, 1.0, i1 / fs)
    phi_before = _measure_phase_at(y, fs, 100.0, i0 - 500, i0, i0)
    phi_after = _measure_phase_at(y, fs, 100.0, i0, i0 + 500, i0)
    dphi = _wrap(phi_after - phi_before)
    assert abs(dphi) > 0.5, dphi


def test_cut_multiple_of_period_continuous():
    # Cut length = exactly one period of 100 Hz (80 samples at 8kHz) -> phase continuous
    fs = 8000.0
    x = _sine(fs, 100.0, 3.0)
    i0 = int(1.0 * fs)
    i1 = i0 + 80  # 80 samples = one 100 Hz period at 8 kHz
    y, _ = apply_cut(x, fs, 1.0, i1 / fs)
    phi_before = _measure_phase_at(y, fs, 100.0, i0 - 500, i0, i0)
    phi_after = _measure_phase_at(y, fs, 100.0, i0, i0 + 500, i0)
    dphi = _wrap(phi_after - phi_before)
    assert abs(dphi) < 0.05, dphi


def test_insert_length_and_truth():
    fs = 8000.0
    x = _sine(fs, 100.0, 4.0)
    seg = _sine(fs, 100.0, 0.5)
    y, truth = apply_insert(x, fs, 1.5, seg)
    assert truth.type == "insert"
    assert truth.t_start_s == pytest.approx(1.5, abs=1e-9)
    assert truth.t_end_s == pytest.approx(2.0, abs=1e-9)
    assert len(y) == len(x) + len(seg)


def test_splice_length_and_truth():
    fs = 8000.0
    x_a = _sine(fs, 100.0, 4.0)
    x_b = _sine(fs, 100.0, 4.0)
    y, truth = apply_splice(x_a, x_b, fs, 2.0)
    assert truth.type == "splice"
    assert truth.t_start_s == truth.t_end_s == pytest.approx(2.0)
    assert len(y) == len(x_a)  # equal-length inputs


def test_speed_change_raises_freq():
    fs = 8000.0
    x = _sine(fs, 100.0, 20.0)
    y, truth = apply_speed_change(x, fs, 1.02)
    assert truth.type == "speed_change"
    assert truth.params["factor"] == pytest.approx(1.02)
    # Peak should now be at ~102 Hz
    n = len(y)
    X = np.fft.rfft(y * np.hanning(n))
    mag = np.abs(X)
    freqs = np.fft.rfftfreq(n, 1.0 / fs)
    mask = (freqs >= 95.0) & (freqs <= 110.0)
    idx = np.where(mask)[0]
    j = int(idx[np.argmax(mag[idx])])
    df = freqs[1] - freqs[0]
    if 0 < j < len(mag) - 1:
        a = np.log(mag[j - 1] + 1e-30)
        b = np.log(mag[j] + 1e-30)
        c = np.log(mag[j + 1] + 1e-30)
        denom = (a - 2 * b + c)
        delta = 0.5 * (a - c) / denom if denom != 0 else 0.0
        f_peak = freqs[j] + delta * df
    else:
        f_peak = freqs[j]
    expected = 100.0 * truth.params["factor_actual"]
    assert abs(f_peak - expected) < 0.1, (f_peak, expected)


def test_speed_change_length():
    fs = 8000.0
    x = _sine(fs, 100.0, 10.0)
    y, truth = apply_speed_change(x, fs, 1.02)
    expected_len = int(round(len(x) * (1.0 / truth.params["factor_actual"])))
    # resample_poly may return ceil-based length; allow ±2 samples
    assert abs(len(y) - expected_len) <= 2


def test_crossfade_too_long_raises():
    fs = 8000.0
    x = _sine(fs, 100.0, 2.0)
    with pytest.raises(ValueError):
        apply_cut(x, fs, 0.5, 0.501, crossfade_ms=1000.0)


def test_invalid_inputs():
    fs = 8000.0
    x = _sine(fs, 100.0, 2.0)
    with pytest.raises(ValueError):
        apply_cut(x, 500.0, 0.5, 1.0)  # fs too low
    with pytest.raises(ValueError):
        apply_cut(x, fs, 1.0, 0.5)     # end < start
    with pytest.raises(ValueError):
        apply_cut(x, fs, 1.0, 999.0)   # past end
    with pytest.raises(ValueError):
        apply_speed_change(x, fs, 0.0)  # factor <= 0
