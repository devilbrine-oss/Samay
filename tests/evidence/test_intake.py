"""Tests for app.evidence.intake (the intake procedure, end to end on the filesystem)."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from app.evidence.intake import intake_audio, read_manifest
from app.evidence.validation import EvidenceError
from app.schemas.platform import EvidenceManifest


def wav_bytes(path: Path, seconds: float = 2.0, sr: int = 8000) -> bytes:
    sf.write(str(path), np.zeros(int(seconds * sr), dtype=np.float32), sr, subtype="PCM_16")
    return path.read_bytes()


def _intake(data: bytes, *, name: str = "clip.wav", **kwargs) -> EvidenceManifest:
    return intake_audio(chunks=[data], original_filename=name, consent_recorded=True, **kwargs)


def test_intake_creates_the_documented_layout(tmp_path, monkeypatch):
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path))
    payload = wav_bytes(tmp_path / "src.wav")
    manifest = _intake(payload, recording_start_utc=datetime(2026, 11, 11, 10, 0, tzinfo=timezone.utc))

    assert isinstance(manifest, EvidenceManifest)
    folder = tmp_path / "evidence" / manifest.evidence_id
    assert (folder / "manifest.json").is_file()
    original = folder / "original" / "clip.wav"
    working = folder / "working" / "clip.wav"
    assert original.read_bytes() == payload
    assert working.read_bytes() == payload
    assert manifest.status == "verified"
    assert manifest.original_path == f"evidence/{manifest.evidence_id}/original/clip.wav"
    assert "\\" not in manifest.original_path and not manifest.original_path.startswith("/")
    assert read_manifest(folder).evidence_id == manifest.evidence_id


def test_sidecar_holds_the_keys_the_engine_reads(tmp_path, monkeypatch):
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path))
    manifest = _intake(
        wav_bytes(tmp_path / "src.wav"), name="a.wav",
        recording_start_utc=datetime(2026, 11, 11, 10, 0, tzinfo=timezone.utc),
        clock_uncertainty_ms=250.0, recorder_device="INMP441", environment="room",
        source_distance_m=1.5, data_kind="synthetic", known_transformations=["trim"],
    )
    sidecar = json.loads((tmp_path / "evidence" / manifest.evidence_id / "working" / "a.wav.meta.json")
                         .read_text(encoding="utf-8"))
    assert sidecar["recorded_start_utc"] == "2026-11-11T10:00:00Z"
    assert sidecar["clock_uncertainty_ms"] == 250.0
    assert sidecar["data_kind"] == "synthetic"
    assert sidecar["recording_device"] == "INMP441"
    assert sidecar["known_transformations"] == ["trim"]


def test_consent_is_mandatory(tmp_path, monkeypatch):
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path))
    payload = wav_bytes(tmp_path / "src.wav")
    with pytest.raises(EvidenceError) as exc:
        intake_audio(chunks=[payload], original_filename="a.wav", consent_recorded=False)
    assert exc.value.code == "CONSENT_REQUIRED"
    assert not (tmp_path / "evidence").exists() or not any((tmp_path / "evidence").iterdir())


def test_naive_recording_start_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path))
    with pytest.raises(EvidenceError) as exc:
        _intake(wav_bytes(tmp_path / "src.wav"), recording_start_utc=datetime(2026, 11, 11, 10, 0))
    assert exc.value.code == "INVALID_REQUEST"


def test_failures_leave_no_partial_evidence_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path))
    for payload, name, code in [
        (b"garbage" * 100, "bad.wav", "DECODE_FAILURE"),
        (wav_bytes(tmp_path / "s.wav"), "clip.mp3", "UNSUPPORTED_AUDIO"),
        (b"", "empty.wav", "DECODE_FAILURE"),
    ]:
        with pytest.raises(EvidenceError) as exc:
            _intake(payload, name=name)
        assert exc.value.code == code
    assert not list((tmp_path / "evidence").iterdir())


def test_path_traversal_names_are_sanitised(tmp_path, monkeypatch):
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path))
    manifest = _intake(wav_bytes(tmp_path / "src.wav"), name="../../evil.wav")
    folder = tmp_path / "evidence" / manifest.evidence_id
    assert (folder / "original" / "evil.wav").is_file()
    assert not (tmp_path / "evil.wav").exists()
    assert not (tmp_path.parent / "evil.wav").exists()


def test_oversize_stream_is_refused_and_cleaned_up(tmp_path, monkeypatch):
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path))
    import app.evidence.storage as storage

    payload = wav_bytes(tmp_path / "src.wav")
    monkeypatch.setattr("app.evidence.intake.MAX_UPLOAD_BYTES", 10)
    with pytest.raises(EvidenceError) as exc:
        _intake(payload)
    assert exc.value.code == "FILE_TOO_LARGE"
    assert not list((tmp_path / "evidence").iterdir())


def test_manifest_carries_the_probe_results_and_synthetic_label(tmp_path, monkeypatch):
    monkeypatch.setenv("SAMAY_DATA_ROOT", str(tmp_path))
    manifest = _intake(wav_bytes(tmp_path / "src.wav", seconds=3.0), data_kind="synthetic")
    assert manifest.sample_rate_hz == 8000.0
    assert manifest.n_channels == 1
    assert manifest.duration_s == pytest.approx(3.0, abs=0.02)
    assert manifest.data_kind == "synthetic"
    assert manifest.consent_recorded is True
    assert manifest.size_bytes > 0 and len(manifest.sha256) == 64
