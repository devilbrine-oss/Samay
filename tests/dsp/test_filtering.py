"""Tests for app.dsp.filtering."""
from __future__ import annotations

import numpy as np
import pytest

from app.dsp.filtering import (
    design_bandpass_sos,
    edge_mask,
    narrowband_filter,
    settle_time_s,
)


# --------------------------------------------------------------------------- design
def test_design_bandpass_sos_shape():
    sos = design_bandpass_sos(fs=240.0, f_lo=99.0, f_hi=101.0, order=6)
    assert sos.ndim == 2 and sos.shape[1] == 6


def test_design_bandpass_sos_rejects_bad_band():
    with pytest.raises(ValueError):
        design_bandpass_sos(fs=240.0, f_lo=99.0, f_hi=121.0)  # > Nyquist
    with pytest.raises(ValueError):
        design_bandpass_sos(fs=240.0, f_lo=101.0, f_hi=99.0)  # reversed
    with pytest.raises(ValueError):
        design_bandpass_sos(fs=-1.0, f_lo=99.0, f_hi=101.0)


# --------------------------------------------------------------------------- narrowband_filter
def _settled_slice(x, fs, f_lo, order, extra_s=4.0):
    settle = settle_time_s(fs, f_lo, order) + extra_s
    margin = int(np.ceil(settle * fs))
    return slice(margin, x.size - margin)


def test_narrowband_passes_tone_within_0_5_db():
    fs = 240.0
    n = int(fs * 120.0)
    t = np.arange(n) / fs
    f0 = 100.3
    x = np.cos(2 * np.pi * f0 * t)
    y = narrowband_filter(x, fs, centre_hz=100.0, half_width_hz=1.0, order=6)
    sl = _settled_slice(y, fs, f_lo=99.0, order=6)
    peak_in = float(np.max(np.abs(x[sl])))  # = 1.0 (unit cosine)
    peak_out = float(np.max(np.abs(y[sl])))
    gain_db = 20.0 * np.log10(peak_out / peak_in)
    # < 0.5 dB loss means gain_db > -0.5, gain > 0.944
    assert -0.5 < gain_db < 0.5, f"expected <0.5 dB change, got {gain_db:.3f} dB"


@pytest.mark.parametrize("f_off", [50.0, 150.0])
def test_narrowband_attenuates_out_of_band_by_40db(f_off):
    fs = 240.0
    n = int(fs * 120.0)
    t = np.arange(n) / fs
    x = np.cos(2 * np.pi * f_off * t)
    y = narrowband_filter(x, fs, centre_hz=100.0, half_width_hz=1.0, order=6)
    sl = _settled_slice(y, fs, f_lo=99.0, order=6)
    out_amp = float(np.max(np.abs(y[sl])))
    # in-band residual must be at least 40 dB below the input amplitude (1.0)
    assert out_amp < 0.01, f"expected >40 dB attenuation, got {out_amp:.4g}"


def test_narrowband_is_zero_phase_for_tone_peak():
    # 240 Hz would be only 2.4 samples per 100 Hz period, where the argmax of the
    # sampled cosine is not a phase reference at all (the crest can fall between
    # samples, so the input's own peak index jumps by tens of samples). 2 kHz gives
    # 20 samples/period, so a peak-index comparison actually tests group delay.
    fs = 2000.0
    n = int(fs * 60.0)
    t = np.arange(n) / fs
    f0 = 100.0
    x = np.cos(2 * np.pi * f0 * t)
    y = narrowband_filter(x, fs, centre_hz=100.0, half_width_hz=1.0, order=6)
    # A 60 s tone has thousands of equally-high crests, so comparing argmax indices
    # is ambiguous (it just returns whichever crest the filter's 1.004 overshoot
    # happens to touch). Measure the lag directly: for a zero-phase filter the
    # cross-correlation of input and output must peak at exactly zero delay.
    settle = settle_time_s(fs, 99.0, 6) + 2.0
    margin = int(np.ceil(settle * fs))
    xs = x[margin:margin + int(5 * fs)]
    ys = y[margin:margin + int(5 * fs)]
    lags = np.arange(-40, 41)
    xcorr = [float(np.dot(np.roll(ys, int(L)), xs)) for L in lags]
    best_lag = int(lags[int(np.argmax(xcorr))])
    assert best_lag == 0, f"zero-phase filter must have zero lag, got {best_lag} samples"


def test_narrowband_impulse_response_is_symmetric():
    fs = 240.0
    n = 4001
    x = np.zeros(n)
    centre = n // 2
    x[centre] = 1.0
    y = narrowband_filter(x, fs, centre_hz=100.0, half_width_hz=1.0, order=4)
    k = 20
    left = y[centre - k:centre]  # (k,)
    right = y[centre + 1:centre + 1 + k][::-1]  # mirror image
    np.testing.assert_allclose(left, right, atol=1e-10, rtol=0)


def test_narrowband_rejects_bad_band():
    x = np.zeros(1000)
    with pytest.raises(ValueError):
        narrowband_filter(x, 240.0, centre_hz=100.0, half_width_hz=200.0)
    with pytest.raises(ValueError):
        narrowband_filter(x, 240.0, centre_hz=0.0, half_width_hz=1.0)
    with pytest.raises(ValueError):
        narrowband_filter(x, 240.0, centre_hz=100.0, half_width_hz=0.0)


# --------------------------------------------------------------------------- settling helpers
def test_settle_time_increases_with_order():
    assert settle_time_s(240.0, 99.0, 2) < settle_time_s(240.0, 99.0, 6)


def test_settle_time_positive():
    assert settle_time_s(240.0, 99.0, 6) > 0.0


def test_settle_time_rejects_bad():
    with pytest.raises(ValueError):
        settle_time_s(-1.0, 99.0, 6)
    with pytest.raises(ValueError):
        settle_time_s(240.0, 0.0, 6)
    with pytest.raises(ValueError):
        settle_time_s(240.0, 99.0, 0)


def test_edge_mask_masks_both_edges():
    fs = 100.0
    n = 2000
    mask = edge_mask(n, fs, settle_s=2.0)
    assert mask.dtype == bool
    assert mask.size == n
    margin = int(np.ceil(2.0 * fs))  # 200 samples
    assert not mask[:margin].any()
    assert not mask[-margin:].any()
    assert mask[margin:n - margin].all()


def test_edge_mask_short_signal_returns_all_false():
    mask = edge_mask(10, 100.0, settle_s=1.0)  # needs 200 samples of margin
    assert not mask.any()


def test_edge_mask_zero_settle_returns_all_true():
    mask = edge_mask(100, 100.0, settle_s=0.0)
    assert mask.all()
