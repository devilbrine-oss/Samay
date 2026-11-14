"""Tests for app.acquisition.reference_ingest (session directory writer)."""
from __future__ import annotations

import hashlib
import json
import threading
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest

from app.acquisition import protocol as p
from app.acquisition.reference_ingest import ReferenceIngestor
from app.acquisition.simulator import FaultPlan, SimulatedDevice

T0 = datetime(2026, 11, 10, 10, 0, tzinfo=timezone.utc)
EPOCH_NS = int(T0.timestamp()) * 1_000_000_000


def _requires_pandas():
    try:
        import pandas  # noqa: F401

        return True
    except Exception:  # pragma: no cover - environment specific
        return False


requires_pandas = pytest.mark.skipif(not _requires_pandas(), reason="pandas unavailable in this environment")


def _ingest(session_dir: Path, sim: SimulatedDevice, *, session_id: str = "REF-20261110-100000-ab12"):
    ingestor = ReferenceIngestor(
        session_dir, session_id=session_id, device_id=sim.device_id,
        firmware_version=sim.firmware, fs_nominal_hz=sim.fs_hz,
        block_samples=sim.block_samples, data_kind="synthetic",
    )
    parser = p.FrameParser()
    for chunk in sim.byte_stream():
        for frame in parser.feed(chunk):
            if isinstance(frame, p.RefBlock):
                host_ns = EPOCH_NS + int(frame.sample_index / sim.fs_true_hz * 1e9)
                ingestor.handle_block(frame, host_utc_ns=host_ns, host_monotonic_ns=host_ns)
    stats = ingestor.close()
    return ingestor, stats, parser


def _blocks(session_dir: Path) -> list[dict]:
    with (session_dir / "blocks.jsonl").open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def test_clean_run_writes_every_sample_and_a_valid_manifest(tmp_path):
    sim = SimulatedDevice(duration_s=60.0, seed=21)
    ingestor, stats, parser = _ingest(tmp_path / "s1", sim)

    on_disk = np.fromfile(tmp_path / "s1" / "samples.bin", dtype="<u2")
    assert np.array_equal(on_disk, sim.sample_counts())
    assert stats.blocks_written == len(_blocks(tmp_path / "s1"))
    assert stats.samples_written == sim.n_total
    assert stats.blocks_lost == 0 and stats.duplicates_dropped == 0
    assert parser.crc_errors == 0

    manifest = json.loads((tmp_path / "s1" / "manifest.json").read_text(encoding="utf-8"))
    for key in ("session_id", "device_id", "firmware_version", "measurement_interface",
                "calibration_id", "sample_dtype", "adc_bits", "fs_nominal_hz", "start_utc",
                "end_utc", "clock_sync_source", "clock_uncertainty_ms", "anchor_sample_index",
                "anchor_utc", "raw_file_sha256", "notes", "data_kind"):
        assert key in manifest
    assert manifest["data_kind"] == "synthetic"
    assert manifest["raw_file_sha256"] == hashlib.sha256((tmp_path / "s1" / "samples.bin").read_bytes()).hexdigest()
    assert manifest["ingest"]["blocks_written"] == stats.blocks_written


def test_dropped_blocks_are_absent_and_counted(tmp_path):
    sim = SimulatedDevice(duration_s=30.0, seed=22, faults=FaultPlan(drop_blocks={5, 6, 7}))
    _, stats, _ = _ingest(tmp_path / "s2", sim)
    rows = _blocks(tmp_path / "s2")
    seqs = [r["seq"] for r in rows]
    assert 5 not in seqs and 6 not in seqs and 7 not in seqs
    assert stats.blocks_lost == 3
    assert stats.samples_lost == 3 * sim.block_samples
    jump = next(r for r in rows if r["seq"] == 8)
    assert jump["sample_index"] == 8 * sim.block_samples


def test_duplicates_are_dropped_once(tmp_path):
    sim = SimulatedDevice(duration_s=20.0, seed=23, faults=FaultPlan(duplicate_blocks={2}))
    _, stats, _ = _ingest(tmp_path / "s3", sim)
    rows = _blocks(tmp_path / "s3")
    assert [r["seq"] for r in rows].count(2) == 1
    assert stats.duplicates_dropped == 1


def test_swapped_blocks_are_not_reordered(tmp_path):
    sim = SimulatedDevice(duration_s=20.0, seed=24, faults=FaultPlan(swap_with_next={1}))
    _, stats, _ = _ingest(tmp_path / "s4", sim)
    rows = _blocks(tmp_path / "s4")
    seqs = [r["seq"] for r in rows]
    assert 1 not in seqs
    assert stats.out_of_order_dropped == 1


def test_corrupted_blocks_never_reach_the_ingestor(tmp_path):
    sim = SimulatedDevice(duration_s=20.0, seed=25, faults=FaultPlan(corrupt_blocks={2}))
    _, stats, parser = _ingest(tmp_path / "s5", sim)
    assert parser.crc_errors >= 1
    assert stats.blocks_lost == 1


def test_reset_is_preserved_and_counted(tmp_path):
    sim = SimulatedDevice(duration_s=20.0, block_samples=1000, seed=26,
                          faults=FaultPlan(reset_at_block=5))
    _, stats, _ = _ingest(tmp_path / "s6", sim)
    rows = _blocks(tmp_path / "s6")
    assert stats.resets == 1
    assert any(r["flags"] & 4 for r in rows)


def test_overrun_flag_is_preserved(tmp_path):
    sim = SimulatedDevice(duration_s=10.0, seed=27, faults=FaultPlan(overrun_blocks={1}))
    _, stats, _ = _ingest(tmp_path / "s7", sim)
    rows = _blocks(tmp_path / "s7")
    assert stats.overrun_blocks == 1
    assert next(r for r in rows if r["seq"] == 1)["flags"] & 1


def test_garbage_between_frames_is_tolerated(tmp_path):
    sim = SimulatedDevice(duration_s=10.0, seed=28, faults=FaultPlan(garbage_between_frames=9))
    _, stats, _ = _ingest(tmp_path / "s8", sim)
    assert stats.blocks_lost == 0 and stats.blocks_written > 0


def test_existing_session_directory_is_refused(tmp_path):
    sim = SimulatedDevice(duration_s=2.0, seed=29)
    _ingest(tmp_path / "s9", sim)
    with pytest.raises(FileExistsError):
        ReferenceIngestor(tmp_path / "s9", session_id="REF-20261110-100000-cd34",
                          device_id="x", firmware_version="y", fs_nominal_hz=2000.0,
                          block_samples=1000)


def test_crash_without_close_leaves_a_loadable_session(tmp_path):
    sim = SimulatedDevice(duration_s=10.0, seed=30)
    ingestor = ReferenceIngestor(tmp_path / "s10", session_id="REF-20261110-100000-ef56",
                                 device_id=sim.device_id, firmware_version=sim.firmware,
                                 fs_nominal_hz=sim.fs_hz, block_samples=sim.block_samples,
                                 data_kind="synthetic")
    parser = p.FrameParser()
    for chunk in sim.byte_stream():
        for frame in parser.feed(chunk):
            if isinstance(frame, p.RefBlock):
                ingestor.handle_block(frame, host_utc_ns=EPOCH_NS, host_monotonic_ns=0)
    # No close(): simulate a crash. Everything flushed must still be readable.
    manifest = json.loads((tmp_path / "s10" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["end_utc"] is None
    assert len(_blocks(tmp_path / "s10")) > 0
    assert (tmp_path / "s10" / "samples.bin").stat().st_size > 0
    ingestor._samples_fh.close()
    ingestor._blocks_fh.close()


def test_two_ingestors_run_concurrently_without_interference(tmp_path):
    def run(seed: int, folder: str) -> None:
        sim = SimulatedDevice(duration_s=10.0, seed=seed)
        _ingest(tmp_path / folder, sim, session_id=f"REF-20261110-1000{seed:02d}-ab12")

    threads = [threading.Thread(target=run, args=(31, "a")), threading.Thread(target=run, args=(32, "b"))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    a = np.fromfile(tmp_path / "a" / "samples.bin", dtype="<u2")
    b = np.fromfile(tmp_path / "b" / "samples.bin", dtype="<u2")
    assert a.size and b.size and not np.array_equal(a[: len(b)], b[: len(a)])


def test_rejected_block_is_counted_and_never_repaired(tmp_path):
    sim = SimulatedDevice(duration_s=5.0, seed=33)
    ingestor = ReferenceIngestor(tmp_path / "s11", session_id="REF-20261110-100000-1122",
                                 device_id=sim.device_id, firmware_version=sim.firmware,
                                 fs_nominal_hz=sim.fs_hz, block_samples=sim.block_samples,
                                 adc_bits=8)
    bad = p.RefBlock(seq=0, sample_index=0, n_samples=4, flags=0, ticks_us_start=0,
                     ticks_us_end=3, samples_le=np.array([3000, 3000, 3000, 3000], dtype="<u2").tobytes())
    assert ingestor.handle_block(bad, host_utc_ns=EPOCH_NS, host_monotonic_ns=0) == "rejected"
    stats = ingestor.close()
    assert stats.rejected_blocks == 1 and stats.blocks_written == 0
    assert (tmp_path / "s11" / "samples.bin").stat().st_size == 0


@requires_pandas
def test_session_loads_with_the_real_loader_and_warns_about_gaps(tmp_path):
    from app.dsp.reference_loader import load_reference_session

    clean = SimulatedDevice(duration_s=20.0, seed=34)
    _ingest(tmp_path / "clean", clean, session_id="REF-20261110-110000-ab12")
    loaded = load_reference_session(tmp_path / "clean")
    assert np.array_equal(loaded.samples, clean.sample_counts())
    assert not any("gap" in w for w in loaded.load_warnings)

    lossy = SimulatedDevice(duration_s=20.0, seed=35, faults=FaultPlan(drop_blocks={3}))
    _ingest(tmp_path / "lossy", lossy, session_id="REF-20261110-110000-cd34")
    loaded_lossy = load_reference_session(tmp_path / "lossy")
    assert any("gap" in w for w in loaded_lossy.load_warnings)
