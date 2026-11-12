"""Tests for app.dsp.filtering."""
from __future__ import annotations

import numpy as np
from scipy.signal import hilbert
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
    """Zero phase == zero group delay: a tone BURST must not move.

    A continuous flat-envelope tone cannot test this: every crest is equally high,
    so argmax picks an arbitrary one (the original test compared such indices and
    failed by 12 922 samples), and a pure tone with an integer number of periods
    in the window makes cross-correlation flat at every lag. A Gaussian-enveloped
    burst has one unambiguous reference point, and a zero-phase filter must keep
    it at the same sample.
    """
    fs = 2000.0
    n = int(fs * 60.0)
    t = np.arange(n) / fs
    f0 = 100.0
    centre_s = 30.0
    width_s = 0.5
    envelope = np.exp(-0.5 * ((t - centre_s) / width_s) ** 2)
    x = np.cos(2 * np.pi * f0 * t) * envelope
    y = narrowband_filter(x, fs, centre_hz=100.0, half_width_hz=1.0, order=6)

    settle = settle_time_s(fs, 99.0, 6) + 2.0
    lo, hi = int(np.ceil(settle * fs)), int(n - np.ceil(settle * fs))
    env_x = np.abs(hilbert(x[lo:hi]))
    env_y = np.abs(hilbert(y[lo:hi]))
    peak_x = int(np.argmax(env_x))
    peak_y = int(np.argmax(env_y))
    assert abs(peak_y - peak_x) <= 1, (
        f"zero-phase filter shifted the burst envelope by {peak_y - peak_x} samples"
    )
    # and the filtered burst is still centred on the same time
    padded = np.zeros(n)
    padded[lo:hi] = env_y
    centroid = float(np.sum(t * padded) / np.sum(padded))
    assert abs(centroid - centre_s) < 0.05, f"envelope centroid {centroid:.3f}s vs {centre_s}s"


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
