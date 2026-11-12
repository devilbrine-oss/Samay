"""Tests for app.synthetic.reference."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import numpy as np
import pytest

from app.synthetic.grid import GridParams, make_grid_trace
from app.synthetic.reference import ReferenceSynthParams, write_reference_session


def _flat_trace(duration_s: float, offset_hz: float = 0.0):
    t0 = datetime(2026, 11, 10, 10, 0, 0, tzinfo=timezone.utc)
    return make_grid_trace(
        duration_s, 1.0,
        params=GridParams(ou_std_hz=0.0, slow_std_hz=0.0, mean_offset_hz=offset_hz),
        seed=0, t0_utc=t0,
    )


def test_files_written(tmp_path):
    tr = _flat_trace(10.0)
    write_reference_session(tmp_path / "ref", tr,
                            ReferenceSynthParams(fs_hz=2000.0, block_samples=1000),
                            session_id="T", seed=0)
    d = tmp_path / "ref"
    assert (d / "manifest.json").exists()
    assert (d / "blocks.jsonl").exists()
    assert (d / "samples.bin").exists()


def test_samples_bin_size(tmp_path):
    tr = _flat_trace(10.0)
    write_reference_session(tmp_path / "ref", tr,
                            ReferenceSynthParams(fs_hz=2000.0, block_samples=1000),
                            session_id="T", seed=0)
    raw = (tmp_path / "ref" / "samples.bin").read_bytes()
    n_samples = len(raw) // 2  # uint16
    assert n_samples == 10 * 2000  # 10s * 2000 Hz


def test_adc_range(tmp_path):
    tr = _flat_trace(5.0)
    write_reference_session(tmp_path / "ref", tr,
                            ReferenceSynthParams(fs_hz=2000.0, block_samples=1000),
                            session_id="T", seed=0)
    arr = np.frombuffer((tmp_path / "ref" / "samples.bin").read_bytes(), dtype=np.uint16)
    assert arr.min() >= 0
    assert arr.max() <= 4095


def test_clipping(tmp_path):
    tr = _flat_trace(10.0)
    write_reference_session(
        tmp_path / "ref", tr,
        ReferenceSynthParams(fs_hz=2000.0, block_samples=1000, clip=[(3.0, 4.0)]),
        session_id="T", seed=0,
    )
    arr = np.frombuffer((tmp_path / "ref" / "samples.bin").read_bytes(), dtype=np.uint16)
    i0 = int(3.0 * 2000)
    i1 = int(4.0 * 2000)
    seg = arr[i0:i1]
    n_sat = int(np.sum((seg == 0) | (seg == 4095)))
    assert n_sat / len(seg) >= 0.05, (n_sat, len(seg))


def test_zero_crossing_freq_clean(tmp_path):
    # Clean noiseless session: zero-crossing freq should match 50 Hz
    tr = _flat_trace(60.0)  # constant 50 Hz
    write_reference_session(
        tmp_path / "ref", tr,
        ReferenceSynthParams(fs_hz=2000.0, block_samples=1000,
                             noise_counts=0.0, harmonic3_ratio=0.0),
        session_id="T", seed=0,
    )
    arr = np.frombuffer((tmp_path / "ref" / "samples.bin").read_bytes(), dtype=np.uint16)
    x = arr.astype(np.float64) - 2048.0
    signs = np.sign(x)
    crossings = np.where((signs[:-1] < 0) & (signs[1:] >= 0))[0]
    assert len(crossings) >= 2
    periods = np.diff(crossings) / 2000.0
    freqs = 1.0 / periods
    # Exclude pathological outliers (< 1 cross near zero-mean noise)
    freqs = freqs[np.isfinite(freqs)]
    rms_err = float(np.sqrt(np.mean((freqs - 50.0) ** 2)))
    assert rms_err < 0.005, rms_err  # < 5 mHz RMS


def test_gap_blocks_absent(tmp_path):
    tr = _flat_trace(10.0)
    write_reference_session(
        tmp_path / "ref", tr,
        ReferenceSynthParams(fs_hz=2000.0, block_samples=1000, gaps=[(3.0, 4.0)]),
        session_id="T", seed=0,
    )
    with open(tmp_path / "ref" / "blocks.jsonl", encoding="utf-8") as f:
        blocks = [json.loads(line) for line in f if line.strip()]
    sample_indices = [b["sample_index"] for b in blocks]
    # Gap [3.0, 4.0) means block covering samples [6000, 8000) is dropped
    # -> sample_index should jump from 5000 (end of block 5) to 8000 (start of block 8)
    assert 6000 not in sample_indices
    assert 7000 not in sample_indices
    # Verify contiguous offset (file positions)
    total_written = 0
    for b in blocks:
        assert b["offset_samples"] == total_written
        total_written += b["n_samples"]
    # Total samples written = 20000 - 2000 = 18000
    assert total_written == 20000 - 2000


def test_manifest_keys(tmp_path):
    tr = _flat_trace(5.0)
    write_reference_session(tmp_path / "ref", tr,
                            ReferenceSynthParams(fs_hz=2000.0, block_samples=1000),
                            session_id="ABCD", seed=0)
    m = json.loads((tmp_path / "ref" / "manifest.json").read_text())
    required = [
        "session_id", "device_id", "firmware_version", "measurement_interface",
        "calibration_id", "data_kind", "sample_dtype", "adc_bits",
        "fs_nominal_hz", "start_utc", "end_utc", "clock_sync_source",
        "clock_uncertainty_ms", "anchor_sample_index", "anchor_utc",
    ]
    for k in required:
        assert k in m, k
    assert m["data_kind"] == "synthetic"
    assert m["sample_dtype"] == "uint16_le"
    assert m["session_id"] == "ABCD"


def test_block_fields_and_seq(tmp_path):
    tr = _flat_trace(5.0)
    write_reference_session(tmp_path / "ref", tr,
                            ReferenceSynthParams(fs_hz=2000.0, block_samples=1000),
                            session_id="T", seed=0)
    with open(tmp_path / "ref" / "blocks.jsonl", encoding="utf-8") as f:
        blocks = [json.loads(line) for line in f if line.strip()]
    # 5s * 2000 Hz / 1000 = 10 blocks
    assert len(blocks) == 10
    for i, b in enumerate(blocks):
        assert b["seq"] == i
        assert b["sample_index"] == i * 1000
        assert b["n_samples"] == 1000
        assert b["offset_samples"] == i * 1000
        for k in ("ticks_us_start", "ticks_us_end", "host_utc_ns",
                  "host_monotonic_ns", "flags"):
            assert k in b


def test_fs_error_ppm_visible_in_ticks(tmp_path):
    tr = _flat_trace(5.0)
    write_reference_session(
        tmp_path / "ref", tr,
        ReferenceSynthParams(fs_hz=2000.0, block_samples=1000,
                             fs_error_ppm=1000.0, noise_counts=0.0,
                             harmonic3_ratio=0.0),
        session_id="T", seed=0,
    )
    # True fs = 2000 * (1 + 1000e-6) = 2002 Hz. Duration = 5s. Total samples = 5 * 2002 = 10010
    raw = (tmp_path / "ref" / "samples.bin").read_bytes()
    assert len(raw) // 2 == int(round(5.0 * 2000.0 * (1.0 + 1000e-6)))
