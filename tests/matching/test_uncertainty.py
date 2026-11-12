"""Tests for app.matching.uncertainty."""
from __future__ import annotations

import numpy as np
import pytest

from app.matching.uncertainty import timestamp_uncertainty_ms


def test_basic_budget_and_status():
    lags_s = np.arange(10, dtype=np.float64)
    rho = np.array([0.1, 0.2, 0.3, 0.5, 0.7, 0.6, 0.4, 0.3, 0.2, 0.1])
    best = 4
    out = timestamp_uncertainty_ms(
        lags_s, rho, best,
        step_s=1.0,
        reference_clock_uncertainty_ms=50.0,
        audio_start_uncertainty_ms=200.0,
        window_s=16.0,
    )
    assert out["status"] == "uncalibrated"
    assert out["total_ms"] > 0
    c = out["components_ms"]
    assert "grid_resolution_ms" in c and c["grid_resolution_ms"] > 0
    assert "peak_halfwidth_ms" in c
    assert "reference_clock_ms" in c and c["reference_clock_ms"] == 50.0
    assert "audio_clock_ms" in c and c["audio_clock_ms"] == 200.0
    assert "analysis_window_ms" in c
    # RSS
    rss = np.sqrt(sum(v * v for v in c.values()))
    assert out["total_ms"] == pytest.approx(rss, rel=1e-9)


def test_wider_peak_gives_larger_half_width():
    lags_s = np.arange(10, dtype=np.float64)
    # narrow peak
    rho_narrow = np.array([0.1, 0.1, 0.3, 0.6, 0.9, 0.6, 0.3, 0.1, 0.1, 0.1])
    # wider plateau
    rho_wide = np.array([0.1, 0.5, 0.7, 0.85, 0.9, 0.85, 0.7, 0.5, 0.1, 0.1])
    out_n = timestamp_uncertainty_ms(
        lags_s, rho_narrow, 4,
        step_s=1.0, reference_clock_uncertainty_ms=10.0,
        audio_start_uncertainty_ms=10.0, window_s=None,
    )
    out_w = timestamp_uncertainty_ms(
        lags_s, rho_wide, 4,
        step_s=1.0, reference_clock_uncertainty_ms=10.0,
        audio_start_uncertainty_ms=10.0, window_s=None,
    )
    assert out_w["components_ms"]["peak_halfwidth_ms"] > out_n["components_ms"]["peak_halfwidth_ms"]
    assert out_w["total_ms"] > out_n["total_ms"]


def test_missing_clock_components_noted():
    lags_s = np.arange(5, dtype=np.float64)
    rho = np.array([0.1, 0.4, 0.9, 0.4, 0.1])
    out = timestamp_uncertainty_ms(
        lags_s, rho, 2,
        step_s=1.0,
        reference_clock_uncertainty_ms=None,
        audio_start_uncertainty_ms=None,
        window_s=None,
    )
    assert out["components_ms"]["reference_clock_ms"] == 0.0
    assert out["components_ms"]["audio_clock_ms"] == 0.0
    joined = " ".join(out["notes"]).lower()
    assert "incomplete" in joined or "unknown" in joined


def test_calibrated_flag():
    lags_s = np.arange(5, dtype=np.float64)
    rho = np.array([0.1, 0.4, 0.9, 0.4, 0.1])
    out = timestamp_uncertainty_ms(
        lags_s, rho, 2,
        step_s=1.0,
        reference_clock_uncertainty_ms=10.0,
        audio_start_uncertainty_ms=10.0,
        window_s=4.0,
        calibrated=True,
    )
    assert out["status"] == "calibrated"


def test_bad_inputs_raise():
    with pytest.raises(ValueError):
        timestamp_uncertainty_ms(np.arange(3.0), np.arange(3.0), 0, step_s=0.0,
                                 reference_clock_uncertainty_ms=None,
                                 audio_start_uncertainty_ms=None, window_s=None)
    with pytest.raises(ValueError):
        timestamp_uncertainty_ms(np.arange(3.0), np.arange(3.0), 5, step_s=1.0,
                                 reference_clock_uncertainty_ms=None,
                                 audio_start_uncertainty_ms=None, window_s=None)
