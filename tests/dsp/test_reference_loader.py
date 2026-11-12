"""B2-Q tests for app/dsp/reference_loader.py.

Tiny hand-written fixtures (B1 generators not merged yet). All deterministic;
the performance test uses a generous 2 s bound as explicitly required by the
batch spec (typical load ~0.3 s; not a flaky wall-clock dependency).
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.dsp.reference_loader import load_reference_session, load_reference_trace_csv
from app.dsp.types import utc


# --------------------------------------------------------------------------- helpers
def _manifest(**over) -> dict:
    m = {
        "session_id": "REF-TEST-001",
        "device_id": "SAMAY-ESP32-TEST",
        "firmware_version": "0.1.0",
        "measurement_interface": "MODEL-TO-BE-RECORDED",
        "calibration_id": "CAL-TEST",
        "data_kind": "measured",
        "sample_dtype": "uint16_le",
        "adc_bits": 12,
        "fs_nominal_hz": 2000.0,
        "start_utc": "2026-11-10T10:00:00Z",
        "end_utc": None,
        "clock_sync_source": "ntp",
        "clock_uncertainty_ms": 50.0,
        "anchor_sample_index": 0,
        "anchor_utc": "2026-11-10T10:00:00.120Z",
        "raw_file_sha256": None,
        "notes": "",
    }
    m.update(over)
    return m


def _block(seq: int, sample_index: int, n_samples: int, offset: int | None = None, **over) -> dict:
    b = {
        "seq": seq,
        "sample_index": sample_index,
        "n_samples": n_samples,
        "ticks_us_start": sample_index * 500,          # 2000 Hz -> 500 us/sample
        "ticks_us_end": (sample_index + n_samples) * 500 - 1,
        "host_utc_ns": 1789034400000000000 + sample_index * 500000,
        "host_monotonic_ns": 5123456789000 + sample_index * 500000,
        "flags": 0,
        "offset_samples": sample_index if offset is None else offset,
    }
    b.update(over)
    return b


def _write_session(root: Path, blocks: list[dict], samples: np.ndarray, manifest: dict | None = None) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "manifest.json").write_text(json.dumps(_manifest() if manifest is None else manifest), encoding="utf-8")
    (root / "blocks.jsonl").write_text("\n".join(json.dumps(b) for b in blocks) + "\n", encoding="utf-8")
    np.asarray(samples, dtype="<u2").tofile(root / "samples.bin")
    return root


_BASE = pd.Timestamp("2026-11-10T10:00:00Z")


def _iso(sec: float) -> str:
    return (_BASE + pd.Timedelta(seconds=sec)).isoformat().replace("+00:00", "Z")


def _csv(tmp_path: Path, rows: list[tuple], name: str = "ref.csv",
         columns: tuple[str, ...] = ("timestamp_utc", "frequency_hz")) -> Path:
    p = tmp_path / name
    pd.DataFrame(rows, columns=list(columns)).to_csv(p, index=False)
    return p


# --------------------------------------------------------------------------- raw session
def test_clean_session_loads(tmp_path):
    rng = np.random.default_rng(42)
    samples = rng.integers(100, 4000, size=3000, dtype=np.uint16)
    blocks = [_block(1, 0, 1000), _block(2, 1000, 1000), _block(3, 2000, 1000)]
    s = load_reference_session(_write_session(tmp_path / "REF-TEST-001", blocks, samples))
    assert s.session_id == "REF-TEST-001"
    assert s.device_id == "SAMAY-ESP32-TEST"
    assert s.data_kind == "measured"
    assert len(s.blocks) == 3
    assert s.samples.dtype == np.uint16
    np.testing.assert_array_equal(s.samples, samples)
    assert s.load_warnings == []
    assert s.manifest["adc_bits"] == 12


def test_manifest_unknown_keys_preserved(tmp_path):
    samples = np.full(1000, 2048, dtype=np.uint16)
    m = _manifest(extra_field="keep-me")
    s = load_reference_session(_write_session(tmp_path / "s", [_block(1, 0, 1000)], samples, manifest=m))
    assert s.manifest["extra_field"] == "keep-me"


def test_gap_session_reports_gap(tmp_path):
    samples = np.full(2000, 2048, dtype=np.uint16)
    blocks = [_block(1, 0, 1000, offset=0), _block(2, 2000, 1000, offset=1000)]
    s = load_reference_session(_write_session(tmp_path / "s", blocks, samples))
    assert "gap: seq 1->2, missing 1000 samples" in s.load_warnings
    assert len(s.samples) == sum(b.n_samples for b in s.blocks) == 2000


def test_overlap_reported(tmp_path):
    samples = np.full(2000, 2048, dtype=np.uint16)
    blocks = [_block(1, 0, 1000, offset=0), _block(2, 500, 1000, offset=1000)]
    s = load_reference_session(_write_session(tmp_path / "s", blocks, samples))
    assert any("overlap" in w for w in s.load_warnings)


def test_duplicate_and_nonmonotonic_seq_reported(tmp_path):
    samples = np.full(2000, 2048, dtype=np.uint16)
    blocks = [_block(1, 0, 1000), _block(1, 1000, 1000)]
    s = load_reference_session(_write_session(tmp_path / "s", blocks, samples))
    assert any("duplicate seq" in w for w in s.load_warnings)
    blocks = [_block(2, 0, 1000), _block(1, 1000, 1000)]
    s = load_reference_session(_write_session(tmp_path / "s2", blocks, samples))
    assert any("non-monotonic seq" in w for w in s.load_warnings)


def test_ticks_backwards_reported(tmp_path):
    samples = np.full(2000, 2048, dtype=np.uint16)
    blocks = [_block(1, 0, 1000), _block(2, 1000, 1000, ticks_us_start=100)]
    s = load_reference_session(_write_session(tmp_path / "s", blocks, samples))
    assert any("ticks_us backwards" in w for w in s.load_warnings)


def test_reset_flag_reported(tmp_path):
    samples = np.full(2000, 2048, dtype=np.uint16)
    blocks = [_block(1, 0, 1000), _block(2, 1000, 1000, flags=4)]
    s = load_reference_session(_write_session(tmp_path / "s", blocks, samples))
    assert any("device reset flagged before seq 2" in w for w in s.load_warnings)


def test_adc_out_of_range_reported_not_repaired(tmp_path):
    samples = np.full(1000, 2048, dtype=np.uint16)
    samples[10] = 4096
    samples[20] = 65535
    s = load_reference_session(_write_session(tmp_path / "s", [_block(1, 0, 1000)], samples))
    assert any("exceed 12-bit range" in w and "4095" in w for w in s.load_warnings)
    assert s.samples[10] == 4096 and s.samples[20] == 65535  # untouched


def test_partial_last_block_truncated_with_warning(tmp_path):
    samples = np.full(1500, 2048, dtype=np.uint16)
    blocks = [_block(1, 0, 1000), _block(2, 1000, 1000)]
    s = load_reference_session(_write_session(tmp_path / "s", blocks, samples))
    assert len(s.samples) == 1500
    assert [b.n_samples for b in s.blocks] == [1000, 500]
    assert any("partial last block" in w for w in s.load_warnings)


def test_size_mismatch_beyond_last_block_raises(tmp_path):
    blocks = [_block(1, 0, 1000), _block(2, 1000, 1000)]
    with pytest.raises(ValueError):
        load_reference_session(_write_session(tmp_path / "s", blocks, np.full(500, 2048, np.uint16)))


def test_extra_samples_raises(tmp_path):
    blocks = [_block(1, 0, 1000), _block(2, 1000, 1000)]
    with pytest.raises(ValueError):
        load_reference_session(_write_session(tmp_path / "s", blocks, np.full(2500, 2048, np.uint16)))


def test_missing_manifest_key_names_key(tmp_path):
    m = _manifest()
    del m["fs_nominal_hz"]
    root = _write_session(tmp_path / "s", [_block(1, 0, 1000)], np.full(1000, 2048, np.uint16), manifest=m)
    with pytest.raises(ValueError, match="fs_nominal_hz"):
        load_reference_session(root)


def test_malformed_block_line_names_line_number(tmp_path):
    root = _write_session(tmp_path / "s", [_block(1, 0, 1000)], np.full(1000, 2048, np.uint16))
    (root / "blocks.jsonl").write_text(
        json.dumps(_block(1, 0, 1000)) + "\n\n{bad json\n", encoding="utf-8"
    )
    with pytest.raises(ValueError, match="line 3"):
        load_reference_session(root)


def test_blank_lines_skipped(tmp_path):
    root = _write_session(tmp_path / "s", [_block(1, 0, 1000)], np.full(2000, 2048, np.uint16))
    lines = "\n" + json.dumps(_block(1, 0, 1000)) + "\n\n" + json.dumps(_block(2, 1000, 1000)) + "\n"
    (root / "blocks.jsonl").write_text(lines, encoding="utf-8")
    s = load_reference_session(root)
    assert len(s.blocks) == 2


def test_data_kind_defaults_to_measured(tmp_path):
    m = _manifest()
    del m["data_kind"]
    root = _write_session(tmp_path / "s", [_block(1, 0, 1000)], np.full(1000, 2048, np.uint16), manifest=m)
    assert load_reference_session(root).data_kind == "measured"


def test_missing_files_raise(tmp_path):
    with pytest.raises(ValueError):
        load_reference_session(tmp_path / "nope")
    root = _write_session(tmp_path / "s", [_block(1, 0, 1000)], np.full(1000, 2048, np.uint16))
    (root / "samples.bin").unlink()
    with pytest.raises(ValueError):
        load_reference_session(root)


def test_performance_14400_blocks(tmp_path):
    # 2 h @ 2000 Hz in 1000-sample blocks. Budget 2 s per batch spec; the
    # loader is O(n_blocks + n_samples) and typically finishes in ~0.3 s.
    n_blocks, per = 14_400, 1000
    root = tmp_path / "REF-PERF"
    root.mkdir()
    (root / "manifest.json").write_text(json.dumps(_manifest(session_id="REF-PERF")), encoding="utf-8")
    lines = []
    for i in range(n_blocks):
        si = i * per
        lines.append(json.dumps({
            "seq": i + 1, "sample_index": si, "n_samples": per,
            "ticks_us_start": si * 500, "ticks_us_end": (si + per) * 500 - 1,
            "host_utc_ns": None, "host_monotonic_ns": None,
            "flags": 0, "offset_samples": si,
        }))
    (root / "blocks.jsonl").write_text("\n".join(lines), encoding="utf-8")
    np.zeros(n_blocks * per, dtype="<u2").tofile(root / "samples.bin")
    t0 = time.perf_counter()
    s = load_reference_session(root)
    elapsed = time.perf_counter() - t0
    assert len(s.blocks) == n_blocks
    assert s.samples.size == n_blocks * per
    assert s.load_warnings == []
    assert elapsed < 2.0, f"load took {elapsed:.2f} s (budget 2 s)"


# --------------------------------------------------------------------------- CSV trace
def test_csv_clean(tmp_path):
    rows = [(_iso(i), 50.0 + 0.01 * np.sin(i / 10.0)) for i in range(180)]
    tr = load_reference_trace_csv(_csv(tmp_path, rows))
    assert tr.kind == "reference" and tr.harmonic == 1 and tr.step_s == 1.0
    assert tr.t0_utc == utc(2026, 11, 10, 10, 0, 0)
    assert len(tr) == 180 and tr.valid.all()
    np.testing.assert_allclose(tr.t_s, np.arange(180) + 0.5)  # bin centres
    np.testing.assert_allclose(tr.freq_hz, [r[1] for r in rows], atol=1e-12)
    assert np.isnan(tr.sigma_hz).all()  # 1 row/bin -> std unavailable
    np.testing.assert_allclose(tr.quality, 1.0)
    assert tr.data_kind == "measured"
    assert tr.meta["source_kind"] == "prerecorded_trace"
    assert tr.meta["session_id"] == "ref"
    assert tr.meta["n_rows"] == 180


def test_csv_two_minute_hole_stays_invalid(tmp_path):
    rows = [(_iso(i), 50.0) for i in range(60)] + [(_iso(i), 50.01) for i in range(180, 240)]
    tr = load_reference_trace_csv(_csv(tmp_path, rows))
    assert len(tr) == 240
    assert np.count_nonzero(~tr.valid) >= 120
    assert not tr.valid[60:180].any()
    assert np.isnan(tr.freq_hz[60:180]).all()  # nothing filled/bridged
    assert tr.valid[:60].all() and tr.valid[180:].all()
    assert tr.meta["n_empty_bins"] == 120


def test_csv_duplicates_keep_first(tmp_path):
    rows = [(_iso(0), 50.01), (_iso(0), 99.0), (_iso(1), 50.02)]
    tr = load_reference_trace_csv(_csv(tmp_path, rows))
    assert len(tr) == 2
    assert tr.freq_hz[0] == pytest.approx(50.01)
    assert tr.meta["n_rows"] == 3
    assert tr.meta["n_duplicate_timestamp_rows"] == 1
    assert any("duplicate" in w for w in tr.meta["warnings"])


def test_csv_negative_frequency_invalid_bin(tmp_path):
    rows = [(_iso(i), 50.0) for i in range(10)]
    rows[5] = (_iso(5), -1.0)
    tr = load_reference_trace_csv(_csv(tmp_path, rows))
    assert not tr.valid[5] and np.isnan(tr.freq_hz[5])
    assert tr.meta["n_invalid_frequency_rows"] == 1
    assert int(tr.valid.sum()) == 9


def test_csv_zero_and_nonfinite_frequency_invalid(tmp_path):
    rows = [(_iso(0), 50.0), (_iso(1), 0.0), (_iso(2), "abc"), (_iso(3), 50.0)]
    tr = load_reference_trace_csv(_csv(tmp_path, rows))
    assert not tr.valid[1] and not tr.valid[2]
    assert tr.meta["n_invalid_frequency_rows"] == 2


def test_csv_unsorted_input_is_sorted(tmp_path):
    rows = [(_iso(2), 50.2), (_iso(0), 50.0), (_iso(1), 50.1)]
    tr = load_reference_trace_csv(_csv(tmp_path, rows))
    np.testing.assert_allclose(tr.freq_hz, [50.0, 50.1, 50.2])


def test_csv_subsecond_binning_sigma_quality(tmp_path):
    rows = [(_iso(0.2), 50.00, 0.8), (_iso(0.7), 50.02, 0.6), (_iso(1.3), 50.01, 0.9)]
    p = _csv(tmp_path, rows, columns=("timestamp_utc", "frequency_hz", "quality_score"))
    tr = load_reference_trace_csv(p)
    assert len(tr) == 2
    assert tr.t0_utc == utc(2026, 11, 10, 10, 0, 0)  # floored to whole second
    assert tr.freq_hz[0] == pytest.approx(50.01)
    # sample std (ddof=1) of [50.00, 50.02] = 0.02/sqrt(2)
    assert tr.sigma_hz[0] == pytest.approx(0.02 / np.sqrt(2), rel=1e-9)
    assert np.isnan(tr.sigma_hz[1])
    assert tr.quality[0] == pytest.approx(0.7)
    assert tr.quality[1] == pytest.approx(0.9)


def test_csv_quality_percent_normalised(tmp_path):
    rows = [(_iso(0), 50.0, 80.0), (_iso(1), 50.0, 60.0)]
    p = _csv(tmp_path, rows, columns=("timestamp_utc", "frequency_hz", "quality_score"))
    tr = load_reference_trace_csv(p)
    np.testing.assert_allclose(tr.quality, [0.8, 0.6])
    assert any("0..100" in w for w in tr.meta["warnings"])


def test_csv_snr_optional_column(tmp_path):
    rows = [(_iso(0), 50.0, 12.0), (_iso(1), 50.0, 15.0)]
    p = _csv(tmp_path, rows, columns=("timestamp_utc", "frequency_hz", "snr_db"))
    tr = load_reference_trace_csv(p)
    assert tr.snr_db is not None
    np.testing.assert_allclose(tr.snr_db, [12.0, 15.0])


def test_csv_empty_header_only(tmp_path):
    p = tmp_path / "empty.csv"
    p.write_text("timestamp_utc,frequency_hz\n", encoding="utf-8")
    tr = load_reference_trace_csv(p)
    assert len(tr) == 0 and tr.t0_utc is None
    assert tr.meta["n_rows"] == 0
    assert tr.meta["warnings"]


def test_csv_missing_column_raises(tmp_path):
    p = tmp_path / "bad.csv"
    p.write_text("timestamp_utc,freq\n2026-11-10T10:00:00Z,50.0\n", encoding="utf-8")
    with pytest.raises(ValueError, match="frequency_hz"):
        load_reference_trace_csv(p)


def test_csv_step_validation_and_synthetic_kind(tmp_path):
    p = _csv(tmp_path, [(_iso(0), 50.0)])
    with pytest.raises(ValueError):
        load_reference_trace_csv(p, step_s=0.0)
    tr = load_reference_trace_csv(p, data_kind="synthetic", session_id="SYN-1")
    assert tr.data_kind == "synthetic"
    assert tr.meta["session_id"] == "SYN-1"


def test_csv_timezone_offset_converted_to_utc(tmp_path):
    rows = [("2026-11-10T15:45:00+05:45", 50.0), ("2026-11-10T15:45:01+05:45", 50.01)]
    tr = load_reference_trace_csv(_csv(tmp_path, rows))
    assert tr.t0_utc == utc(2026, 11, 10, 10, 0, 0)  # Kathmandu offset -> UTC


def test_csv_bad_timestamp_counted_not_silent(tmp_path):
    rows = [("not-a-time", 50.0), (_iso(0), 50.0), (_iso(1), 50.01)]
    tr = load_reference_trace_csv(_csv(tmp_path, rows))
    assert len(tr) == 2
    assert tr.meta["n_invalid_timestamp_rows"] == 1
    assert any("timestamp" in w for w in tr.meta["warnings"])


def test_csv_step_2s_binning(tmp_path):
    rows = [(_iso(i), 50.0 + 0.001 * i) for i in range(6)]
    tr = load_reference_trace_csv(_csv(tmp_path, rows), step_s=2.0)
    assert len(tr) == 3
    assert tr.freq_hz[0] == pytest.approx(50.0005)
    np.testing.assert_allclose(tr.t_s, [1.0, 3.0, 5.0])  # centres of 2 s bins
