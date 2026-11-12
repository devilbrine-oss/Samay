"""Tests for app.dsp.preprocessing."""
from __future__ import annotations

import numpy as np
import pytest

from app.dsp.preprocessing import remove_dc, to_work_rate, work_rate_for


# --------------------------------------------------------------------------- remove_dc
def test_remove_dc_float():
    x = np.array([1.0, 2.0, 3.0, 4.0, 5.0])
    y = remove_dc(x)
    assert y.dtype == np.float64
    assert np.isclose(np.mean(y), 0.0)
    # original unchanged
    np.testing.assert_array_equal(x, np.array([1.0, 2.0, 3.0, 4.0, 5.0]))


def test_remove_dc_integer_dtype_preserved_input():
    x = np.array([100, 200, 300], dtype=np.int16)
    y = remove_dc(x)
    assert y.dtype == np.float64
    assert np.isclose(np.mean(y), 0.0)
    assert x.dtype == np.int16


def test_remove_dc_empty():
    x = np.array([], dtype=np.float64)
    y = remove_dc(x)
    assert y.size == 0


def test_remove_dc_single():
    y = remove_dc(np.array([5.0]))
    assert np.isclose(y[0], 0.0)


def test_remove_dc_all_nan():
    x = np.array([np.nan, np.nan])
    y = remove_dc(x)
    assert np.all(np.isnan(y))


# --------------------------------------------------------------------------- to_work_rate
def test_to_work_rate_returns_exact_target_when_rational_is_simple():
    fs_in = 8000.0
    y, fs_work = to_work_rate(np.zeros(int(fs_in)), fs_in, centre_hz=100.0, factor=2.4)
    assert np.isclose(fs_work, 240.0, atol=1e-12)
    assert y.dtype == np.float64
    assert np.all(np.isfinite(y))


def test_to_work_rate_preserves_in_band_tone():
    fs_in = 8000.0
    duration = 10.0
    t = np.arange(int(fs_in * duration)) / fs_in
    f0 = 100.3
    x = np.cos(2 * np.pi * f0 * t)
    y, fs_work = to_work_rate(x, fs_in, centre_hz=100.0, factor=2.4)
    assert np.isclose(fs_work, 240.0, atol=1e-9)
    # in-band power dominates out-of-band power
    Y = np.abs(np.fft.rfft(y))
    freqs = np.fft.rfftfreq(y.size, d=1.0 / fs_work)
    in_band = (freqs > 99.5) & (freqs < 101.0)
    out_band = (freqs > 10.0) & (freqs < 99.0)
    assert Y[in_band].max() > 20.0 * Y[out_band].max()


def test_to_work_rate_raises_if_fs_too_low():
    with pytest.raises(ValueError, match="below the target"):
        to_work_rate(np.zeros(100), fs_in=100.0, centre_hz=100.0, factor=2.4)


def test_to_work_rate_raises_for_bad_params():
    x = np.zeros(1000)
    with pytest.raises(ValueError):
        to_work_rate(x, fs_in=8000.0, centre_hz=0.0)
    with pytest.raises(ValueError):
        to_work_rate(x, fs_in=8000.0, centre_hz=100.0, factor=0.0)
    with pytest.raises(ValueError):
        to_work_rate(x, fs_in=0.0, centre_hz=100.0)


def test_to_work_rate_output_has_no_nan_for_finite_input():
    fs_in = 8000.0
    x = np.sin(2 * np.pi * 99.5 * np.arange(int(fs_in * 2.0)) / fs_in)
    y, fs_work = to_work_rate(x, fs_in, centre_hz=100.0)
    assert np.all(np.isfinite(y))
    assert np.isclose(y.size, int(2.0 * fs_work), atol=2)


# --------------------------------------------------------------------------- work_rate_for
def test_work_rate_for_matches_to_work_rate():
    fs_in = 8000.0
    predicted = work_rate_for(fs_in, 100.0)
    _, actual = to_work_rate(np.zeros(int(fs_in)), fs_in, 100.0)
    assert np.isclose(predicted, actual)


def test_work_rate_for_raises_bad_params():
    with pytest.raises(ValueError):
        work_rate_for(-1.0, 100.0)
    with pytest.raises(ValueError):
        work_rate_for(8000.0, -100.0)
    with pytest.raises(ValueError):
        work_rate_for(8000.0, 100.0, factor=-1.0)
    with pytest.raises(ValueError, match="below the target"):
        work_rate_for(100.0, 100.0, factor=2.4)


def test_work_rate_for_is_deterministic():
    a = work_rate_for(44100.0, 100.0)
    b = work_rate_for(44100.0, 100.0)
    assert a == b
