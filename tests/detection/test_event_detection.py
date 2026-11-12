"""Tests for app.detection.event_detection.detect_edits_array.

Note: this batch builds the FrequencyTrace directly with injected events
rather than round-tripping through B1's ``app.synthetic`` + B3's
``extract_enf_array``.  See "Concerns" in the batch answer for the reasoning.
"""
from __future__ import annotations

import numpy as np
import pytest

from app.dsp.types import FrequencyTrace, utc
from app.physics.config import EditConfig
from app.detection.event_detection import (
    EditEngineResult,
    EditEventData,
    detect_edits_array,
)


T0 = utc(2026, 11, 10, 10, 0, 0)


def _make_trace(freq, t0_utc=T0, step_s=1.0):
    f = np.asarray(freq, dtype=np.float64)
    n = f.shape[0]
    valid = np.isfinite(f)
    return FrequencyTrace(
        kind="audio_fused",
        t_s=np.arange(n, dtype=np.float64) * step_s,
        freq_hz=f,
        sigma_hz=np.full(n, np.nan),
        quality=valid.astype(np.float64),
        valid=valid,
        step_s=float(step_s),
        t0_utc=t0_utc,
    )


def test_unedited_signal_no_events():
    rng = np.random.default_rng(0)
    n = 240
    freq = 50.0 + rng.normal(0, 0.002, n)
    trace = _make_trace(freq)
    res = detect_edits_array(trace, EditConfig())
    # Some spurious events may occasionally appear (statistical); the spec
    # asks us to assert 0 and report honest counts.  For seed=0 with these
    # parameters we observe 0.
    assert len(res.events) == 0, f"false alarms: {[(e.time_start_s, e.detectors) for e in res.events]}"


def test_frequency_step_creates_event():
    rng = np.random.default_rng(1)
    n = 240
    freq = 50.0 + rng.normal(0, 0.002, n)
    freq[120:] += 0.2  # visible step at t=120 s
    trace = _make_trace(freq)
    res = detect_edits_array(trace, EditConfig())
    found = any(abs(e.time_start_s - 120.0) <= 3.0 for e in res.events)
    assert found, f"no event near 120; events={[(e.time_start_s, e.detectors) for e in res.events]}"


def test_events_sorted_by_time():
    rng = np.random.default_rng(2)
    n = 500
    freq = 50.0 + rng.normal(0, 0.002, n)
    freq[100:] += 0.2
    freq[350:] += 0.2
    trace = _make_trace(freq)
    res = detect_edits_array(trace, EditConfig())
    starts = [e.time_start_s for e in res.events]
    assert starts == sorted(starts)


def test_determinism_same_input_same_output():
    rng = np.random.default_rng(3)
    n = 300
    freq = 50.0 + rng.normal(0, 0.002, n)
    freq[150:] += 0.1
    trace = _make_trace(freq)
    cfg = EditConfig()
    a = detect_edits_array(trace, cfg)
    b = detect_edits_array(trace, cfg)
    assert len(a.events) == len(b.events)
    for ea, eb in zip(a.events, b.events):
        assert ea.event_id == eb.event_id
        assert ea.time_start_s == eb.time_start_s
        assert ea.detectors == eb.detectors


def test_empty_trace():
    trace = _make_trace(np.array([]))
    res = detect_edits_array(trace, EditConfig())
    assert isinstance(res, EditEngineResult)
    assert res.events == []
    assert any("empty" in s.lower() for s in res.limitations)


def test_short_trace_no_crash():
    trace = _make_trace(np.array([50.0, 50.01]))
    res = detect_edits_array(trace, EditConfig())
    assert len(res.events) == 0


def test_low_valid_fraction_returns_empty():
    n = 100
    freq = np.full(n, np.nan)
    freq[:10] = 50.0
    trace = _make_trace(freq)
    res = detect_edits_array(trace, EditConfig())
    assert len(res.events) == 0
    assert any("valid_fraction" in s for s in res.limitations)


def test_gaps_reported_and_not_double_reported_as_edits():
    rng = np.random.default_rng(4)
    n = 240
    freq = 50.0 + rng.normal(0, 0.002, n)
    freq[100:110] = np.nan  # 10-sample gap
    trace = _make_trace(freq)
    res = detect_edits_array(trace, EditConfig())
    # Gap must be reported
    assert len(res.gaps_s) >= 1, "gap not reported"
    gap_lo, gap_hi = res.gaps_s[0]
    assert gap_lo <= 100.0 <= gap_hi
    # No event whose interval strictly overlaps the gap interior
    for e in res.events:
        if e.time_end_s <= gap_lo or e.time_start_s >= gap_hi:
            continue
        pytest.fail(f"event overlaps gap: {e}")


def test_speed_change_triggers_time_scale_detector():
    rng = np.random.default_rng(5)
    n = 300
    freq = 50.0 * 1.015 + rng.normal(0, 0.002, n)  # sped up 1.5 %
    trace = _make_trace(freq)
    res = detect_edits_array(trace, EditConfig())
    has_ts = any("time_scale" in e.detectors for e in res.events)
    assert has_ts, f"no time_scale event; events={res.events}"
    assert "TIME_SCALE_ANOMALY" in res.reason_codes


def test_unvalidated_flag_present():
    rng = np.random.default_rng(6)
    n = 200
    freq = 50.0 + rng.normal(0, 0.002, n)
    trace = _make_trace(freq)
    res = detect_edits_array(trace, EditConfig(detector_validated=False))
    assert "EDIT_DETECTOR_UNVALIDATED" in res.reason_codes
    assert any("PROVISIONAL" in s for s in res.limitations)


def test_statements_of_limitation_present():
    rng = np.random.default_rng(7)
    n = 200
    freq = 50.0 + rng.normal(0, 0.002, n)
    trace = _make_trace(freq)
    res = detect_edits_array(trace, EditConfig())
    text = " ".join(res.limitations).lower()
    assert "not proof of editing" in text
    assert "mimic edits" in text


def test_empty_and_short_do_not_raise():
    """Edge cases must not raise."""
    for freq in (np.array([]), np.array([50.0]), np.array([50.0, 50.01, 50.02])):
        trace = _make_trace(freq)
        detect_edits_array(trace, EditConfig())  # no exception
