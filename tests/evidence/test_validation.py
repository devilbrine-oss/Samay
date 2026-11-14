"""Tests for app.evidence.validation."""
from __future__ import annotations

import numpy as np
import pytest
import soundfile as sf

from app.evidence.validation import (
    ALLOWED_EXTENSIONS, MAX_UPLOAD_BYTES, EvidenceError, probe_audio, sanitize_filename,
    validate_extension,
)


@pytest.mark.parametrize("raw,expected", [
    ("clip.wav", "clip.wav"),
    ("../../evil.wav", "evil.wav"),
    ("..\\..\\evil.wav", "evil.wav"),
    ("my recording (final)!.WAV", "my_recording_final_.wav"),
    ("...hidden.flac", "hidden.flac"),
    ("", "audio"),
    ("...", "audio"),
    ("évidence.wav", "vidence.wav"),
    ("x" * 300 + ".wav", None),  # length only
])
def test_sanitize_filename(raw, expected):
    out = sanitize_filename(raw)
    assert "/" not in out and "\\" not in out
    assert not out.startswith(".")
    assert len(out) <= 80
    if expected is not None:
        assert out.endswith(expected[-4:]) or out == expected
    if expected and expected != "x" * 300 + ".wav":
        assert out == expected


def test_sanitize_keeps_a_lowercase_allowed_extension():
    for raw in ("A.WAV", "b.FLAC"):
        assert sanitize_filename(raw).split(".")[-1] in {e.lstrip(".") for e in ALLOWED_EXTENSIONS}


def test_validate_extension():
    assert validate_extension("a.wav") == ".wav"
    assert validate_extension("a.FLAC") == ".flac"
    with pytest.raises(EvidenceError) as exc:
        validate_extension("a.mp3")
    assert exc.value.code == "UNSUPPORTED_AUDIO"
    assert exc.value.status_code == 400


def _write(path, data, sr=8000):
    sf.write(str(path), data, sr, subtype="PCM_16")
    return path


def test_probe_audio_describes_a_valid_file(tmp_path):
    path = _write(tmp_path / "a.wav", np.zeros(8000, dtype=np.float32))
    info = probe_audio(path)
    assert info["sample_rate_hz"] == 8000.0
    assert info["n_channels"] == 1
    assert info["duration_s"] == pytest.approx(1.0, abs=0.01)
    assert info["bit_depth"] == 16


def test_probe_audio_rejects_garbage(tmp_path):
    path = tmp_path / "bad.wav"
    path.write_bytes(b"not audio at all" * 10)
    with pytest.raises(EvidenceError) as exc:
        probe_audio(path)
    assert exc.value.code == "DECODE_FAILURE"


def test_probe_audio_rejects_empty_short_and_slow_files(tmp_path):
    empty = tmp_path / "empty.wav"
    empty.write_bytes(b"")
    with pytest.raises(EvidenceError):
        probe_audio(empty)

    short = _write(tmp_path / "short.wav", np.zeros(400, dtype=np.float32))
    with pytest.raises(EvidenceError) as exc:
        probe_audio(short)
    assert exc.value.code == "DECODE_FAILURE"

    slow = _write(tmp_path / "slow.wav", np.zeros(800, dtype=np.float32), sr=800)
    with pytest.raises(EvidenceError) as exc:
        probe_audio(slow)
    assert "sample rate" in exc.value.message


def test_upload_cap_is_two_hundred_megabytes():
    assert MAX_UPLOAD_BYTES == 200 * 1024 * 1024
