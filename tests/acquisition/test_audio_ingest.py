"""Tests for app.acquisition.audio_ingest (segmented WAV capture)."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from app.acquisition import protocol as p
from app.acquisition.audio_ingest import AudioIngestor


def block(seq: int, index: int, values: np.ndarray, *, fmt: int = p.FMT_INT16, flags: int = 0) -> p.AudioBlock:
    data = values.astype("<i2").tobytes() if fmt == p.FMT_INT16 else values.astype("<i4").tobytes()
    return p.AudioBlock(seq=seq, sample_index=index, n_samples=len(values), fs_hz=16000,
                        sample_format=fmt, flags=flags, ticks_us_start=0, samples_le=data)


def test_pcm16_samples_are_written_verbatim(tmp_path):
    ingestor = AudioIngestor(tmp_path, fs_hz=16000, sample_format=p.FMT_INT16, device_id="INMP441")
    values = np.array([0, 1, -1, 1234, -1234, 32767, -32768], dtype=np.int16)
    ingestor.add_block(block(0, 0, values), host_utc_ns=0)
    paths = ingestor.finish()
    assert len(paths) == 1
    data, rate = sf.read(str(paths[0]), dtype="int16")
    assert rate == 16000
    assert np.array_equal(data, values)


def test_a_gap_starts_a_new_segment_and_never_inserts_samples(tmp_path):
    ingestor = AudioIngestor(tmp_path, fs_hz=16000, sample_format=p.FMT_INT16, device_id="INMP441")
    first = np.full(100, 1000, dtype=np.int16)
    second = np.full(100, -1000, dtype=np.int16)
    ingestor.add_block(block(0, 0, first), host_utc_ns=0)
    ingestor.add_block(block(1, 100, first), host_utc_ns=0)
    ingestor.add_block(block(4, 400, second), host_utc_ns=0)  # seq 2,3 lost
    paths = ingestor.finish()

    assert len(paths) == 2
    assert paths[0].name == "audio.wav" and paths[1].name == "audio_part2.wav"
    a, _ = sf.read(str(paths[0]), dtype="int16")
    b, _ = sf.read(str(paths[1]), dtype="int16")
    assert a.size == 200 and b.size == 100  # nothing bridged
    segments = json.loads((tmp_path / "segments.json").read_text(encoding="utf-8"))
    assert len(segments["segments"]) == 2
    assert "lost 2 audio block" in segments["segments"][1]["gap_reason"]
    assert segments["segments"][1]["first_sample_index"] == 400


def test_int32_left_justified_is_converted_to_pcm24(tmp_path):
    ingestor = AudioIngestor(tmp_path, fs_hz=16000, sample_format=p.FMT_INT32, device_id="INMP441")
    # left-justified 24-bit: the value shifted left by 8
    values24 = np.array([0, 1, -1, 4_000_000, -4_000_000], dtype=np.int32)
    values32 = values24 << 8
    ingestor.add_block(block(0, 0, values32, fmt=p.FMT_INT32), host_utc_ns=0)
    paths = ingestor.finish()
    info = sf.info(str(paths[0]))
    assert info.subtype == "PCM_24"
    data, _ = sf.read(str(paths[0]), dtype="int32")
    # soundfile left-justifies PCM_24 when reading int32, so >> 8 recovers the 24-bit value.
    assert np.array_equal(data >> 8, values24)
    assert np.array_equal(data, values32)


def test_duplicate_blocks_are_ignored(tmp_path):
    ingestor = AudioIngestor(tmp_path, fs_hz=16000, sample_format=p.FMT_INT16, device_id="X")
    values = np.ones(10, dtype=np.int16)
    ingestor.add_block(block(0, 0, values), host_utc_ns=0)
    ingestor.add_block(block(0, 0, values), host_utc_ns=0)
    paths = ingestor.finish()
    data, _ = sf.read(str(paths[0]), dtype="int16")
    assert data.size == 10


class FakeEvidenceService:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def ingest_existing_file(self, path: Path, **kwargs):
        self.calls.append({"path": path, **kwargs})
        from app.schemas.platform import EvidenceManifest

        return EvidenceManifest(
            evidence_id="EV-20261111-120000-ab12", original_filename=path.name,
            original_path=f"evidence/EV-20261111-120000-ab12/original/{path.name}",
            size_bytes=path.stat().st_size, sha256="a" * 64,
            intake_utc=kwargs["recording_start_utc"], consent_recorded=True,
        )


def test_register_with_evidence_submits_every_segment(tmp_path):
    ingestor = AudioIngestor(tmp_path, fs_hz=16000, sample_format=p.FMT_INT32, device_id="INMP441")
    values = np.zeros(10, dtype=np.int32)
    ingestor.add_block(block(0, 0, values, fmt=p.FMT_INT32), host_utc_ns=0)
    ingestor.add_block(block(5, 50, values, fmt=p.FMT_INT32), host_utc_ns=0)
    fake = FakeEvidenceService()
    ids = ingestor.register_with_evidence(fake, consent_recorded=True, data_kind="synthetic")
    assert len(ids) == 2
    assert all(call["consent_recorded"] for call in fake.calls)
    assert all(call["data_kind"] == "synthetic" for call in fake.calls)
    assert fake.calls[0]["known_transformations"] == ["i2s_int32_to_pcm24"]
    assert fake.calls[0]["recording_start_utc"].tzinfo is not None
    assert fake.calls[0]["clock_uncertainty_ms"] == 500.0


def test_finish_is_idempotent(tmp_path):
    ingestor = AudioIngestor(tmp_path, fs_hz=16000, sample_format=p.FMT_INT16, device_id="X")
    ingestor.add_block(block(0, 0, np.zeros(4, dtype=np.int16)), host_utc_ns=0)
    first = ingestor.finish()
    second = ingestor.finish()
    assert [p.name for p in first] == [p.name for p in second]
    with pytest.raises(RuntimeError):
        ingestor.add_block(block(1, 4, np.zeros(4, dtype=np.int16)), host_utc_ns=0)
