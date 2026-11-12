"""B3-Q tests: audio_loader (deterministic, offline, WAVs generated in tmp_path)."""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from app.dsp import audio_loader
from app.dsp.audio_loader import audio_basic_stats, decode_with_ffmpeg, load_audio
from app.dsp.types import AudioData

FS = 8000  # Hz, well above the 1000 Hz ENF floor and cheap to process
DUR_S = 3.0  # s, above the 2 s minimum
N = int(FS * DUR_S)

_OGG_OK = "OGG" in sf.available_formats() and "VORBIS" in sf.available_subtypes("OGG")


def _sine(freq_hz: float = 100.0, amp: float = 0.2, fs: int = FS, dur_s: float = DUR_S) -> np.ndarray:
    t = np.arange(int(round(fs * dur_s)), dtype=np.float64) / fs
    return amp * np.sin(2.0 * np.pi * freq_hz * t)


def _write(path: Path, samples: np.ndarray, fs: int = FS, subtype: str = "PCM_16") -> Path:
    sf.write(str(path), samples, fs, subtype=subtype)
    return path


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --------------------------------------------------------------------------- decoding
@pytest.mark.parametrize(
    "subtype, bit_depth, tol",
    [
        ("PCM_16", 16, 2.0 ** -15),   # 1 LSB of a 16-bit container = 3.05e-5
        ("PCM_24", 24, 2.0 ** -23),   # 1 LSB of a 24-bit container = 1.19e-7
        ("PCM_32", 32, 2.0 ** -31),   # 1 LSB of a 32-bit container = 4.66e-10
        ("FLOAT", 32, 1e-7),          # float32 relative epsilon ~1.19e-7
        ("DOUBLE", 64, 0.0),          # float64 round-trips exactly
    ],
)
def test_decode_subtypes(tmp_path: Path, subtype: str, bit_depth: int, tol: float) -> None:
    original = _sine()
    path = _write(tmp_path / f"a_{subtype}.wav", original, subtype=subtype)
    audio = load_audio(path)
    assert audio.bit_depth == bit_depth
    assert audio.codec == "PCM_WAV"
    assert audio.sample_rate_hz == float(FS)
    assert audio.n_channels_original == 1
    assert audio.channel_used == "0"
    assert audio.samples.dtype == np.float64
    assert audio.samples.shape == (N,)
    assert audio.duration_s == pytest.approx(DUR_S)
    assert audio.data_kind == "measured"
    assert audio.source_path == str(path.resolve())
    assert audio.start_utc is None and audio.start_utc_uncertainty_ms is None
    assert audio.transformations == [f"decoded {subtype} -> float64", "channel=0"]
    np.testing.assert_allclose(audio.samples, original, atol=tol, rtol=0.0)


def test_flac_is_labelled_pcm_wav(tmp_path: Path) -> None:
    path = _write(tmp_path / "a.flac", _sine(), subtype="PCM_16")
    audio = load_audio(path)
    assert audio.codec == "PCM_WAV"
    assert audio.bit_depth == 16


@pytest.mark.skipif(not _OGG_OK, reason="libsndfile build has no Ogg/Vorbis encoder")
def test_non_pcm_container_uses_subtype_as_codec(tmp_path: Path) -> None:
    sf.write(str(tmp_path / "a.ogg"), _sine(), FS, format="OGG", subtype="VORBIS")
    audio = load_audio(tmp_path / "a.ogg")
    assert audio.codec == "VORBIS"
    assert audio.bit_depth is None


def test_amplitude_is_not_normalised(tmp_path: Path) -> None:
    quiet = _sine(amp=0.001)
    path = _write(tmp_path / "quiet.wav", quiet, subtype="DOUBLE")
    audio = load_audio(path)
    # exact float64 container: no gain, no normalisation, no DC removal
    np.testing.assert_array_equal(audio.samples, quiet)
    assert audio_basic_stats(audio)["peak_abs"] == pytest.approx(0.001, abs=1e-12)


# --------------------------------------------------------------------------- channels
def test_stereo_channel_selection(tmp_path: Path) -> None:
    left = _sine(100.0, 0.2)
    right = _sine(150.0, 0.4)
    stereo = np.column_stack([left, right])
    path = _write(tmp_path / "stereo.wav", stereo, subtype="DOUBLE")

    ch1 = load_audio(path, channel=1)
    assert ch1.n_channels_original == 2
    assert ch1.channel_used == "1"
    assert ch1.transformations == ["decoded DOUBLE -> float64", "channel=1"]
    np.testing.assert_array_equal(ch1.samples, right)

    mean = load_audio(path, channel="mean")
    assert mean.channel_used == "mean"
    assert "channel=mean" in mean.transformations
    np.testing.assert_allclose(mean.samples, 0.5 * (left + right), atol=1e-15, rtol=0.0)

    ch0 = load_audio(path)
    np.testing.assert_array_equal(ch0.samples, left)


@pytest.mark.parametrize("channel", [2, -1, "left", "", 1.0, True])
def test_invalid_channel(tmp_path: Path, channel: object) -> None:
    path = _write(tmp_path / "stereo.wav", np.column_stack([_sine(), _sine()]), subtype="FLOAT")
    with pytest.raises(ValueError, match="channel"):
        load_audio(path, channel=channel)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- validation
def test_too_low_sample_rate(tmp_path: Path) -> None:
    path = _write(tmp_path / "slow.wav", _sine(fs=500, dur_s=4.0), fs=500)
    with pytest.raises(ValueError, match="^sample rate too low for ENF harmonics$"):
        load_audio(path)


def test_too_short(tmp_path: Path) -> None:
    path = _write(tmp_path / "short.wav", _sine(dur_s=1.5))
    with pytest.raises(ValueError, match="too short"):
        load_audio(path)


def test_exactly_two_seconds_is_accepted(tmp_path: Path) -> None:
    path = _write(tmp_path / "exact.wav", _sine(dur_s=2.0))
    assert load_audio(path).duration_s == pytest.approx(2.0)


def test_empty_file(tmp_path: Path) -> None:
    path = _write(tmp_path / "empty.wav", np.zeros((0, 1), dtype=np.float64))
    with pytest.raises(ValueError, match="too short"):
        load_audio(path)


def test_non_finite_samples_are_rejected_not_repaired(tmp_path: Path) -> None:
    broken = _sine()
    broken[[10, 20, 30]] = np.nan
    broken[40] = np.inf
    path = _write(tmp_path / "nan.wav", broken, subtype="FLOAT")
    with pytest.raises(ValueError, match="4 non-finite sample"):
        load_audio(path)
    # file untouched and still NaN (FLOAT container preserves NaN; PCM would not)
    assert np.isnan(sf.read(str(path), dtype="float64")[0][10])


def test_missing_and_non_file_paths(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_audio(tmp_path / "nope.wav")
    with pytest.raises(ValueError, match="not a file"):
        load_audio(tmp_path)


def test_digital_silence_is_allowed_with_warning(tmp_path: Path) -> None:
    path = _write(tmp_path / "silence.wav", np.zeros(N, dtype=np.float64))
    audio = load_audio(path)
    assert "warning: digital silence" in audio.transformations
    stats = audio_basic_stats(audio)
    assert stats == {"rms": 0.0, "peak_abs": 0.0, "clipping_ratio": 0.0, "dc_offset": 0.0,
                     "duration_s": DUR_S}


# --------------------------------------------------------------------------- sidecar
def _sidecar_payload() -> dict:
    return {
        "sample_id": "AUD-20261110-001",
        "recorded_start_utc": "2026-11-10T10:05:00Z",
        "clock_uncertainty_ms": 200.0,
        "data_kind": "measured",
        "recording_device": "INMP441",
        "consent_recorded": True,
    }


def test_sidecar_full_path_variant(tmp_path: Path) -> None:
    path = _write(tmp_path / "rec.wav", _sine())
    (tmp_path / "rec.wav.meta.json").write_text(json.dumps(_sidecar_payload()), encoding="utf-8")
    audio = load_audio(path, evidence_id="EV-1", source_sha256="deadbeef")
    assert audio.start_utc == datetime(2026, 11, 10, 10, 5, 0, tzinfo=timezone.utc)
    assert audio.start_utc.tzinfo is timezone.utc
    assert audio.start_utc_uncertainty_ms == 200.0
    assert audio.data_kind == "measured"
    assert audio.evidence_id == "EV-1"
    assert audio.source_sha256 == "deadbeef"  # passed through, never computed
    assert not any(t.startswith("sidecar") for t in audio.transformations)


def test_sidecar_stem_variant_and_synthetic_kind(tmp_path: Path) -> None:
    path = _write(tmp_path / "rec.wav", _sine())
    payload = _sidecar_payload() | {"data_kind": "synthetic"}
    (tmp_path / "rec.meta.json").write_text(json.dumps(payload), encoding="utf-8")
    audio = load_audio(path)
    assert audio.data_kind == "synthetic"
    assert audio.start_utc == datetime(2026, 11, 10, 10, 5, 0, tzinfo=timezone.utc)


def test_sidecar_naive_timestamp_warns(tmp_path: Path) -> None:
    path = _write(tmp_path / "rec.wav", _sine())
    payload = _sidecar_payload() | {"recorded_start_utc": "2026-11-10T10:05:00"}
    (tmp_path / "rec.wav.meta.json").write_text(json.dumps(payload), encoding="utf-8")
    audio = load_audio(path)
    assert audio.start_utc == datetime(2026, 11, 10, 10, 5, 0, tzinfo=timezone.utc)
    assert any("naive" in t and t.startswith("warning:") for t in audio.transformations)


def test_sidecar_offset_timestamp_is_converted(tmp_path: Path) -> None:
    path = _write(tmp_path / "rec.wav", _sine())
    payload = _sidecar_payload() | {"recorded_start_utc": "2026-11-10T15:50:00+05:45"}
    (tmp_path / "rec.wav.meta.json").write_text(json.dumps(payload), encoding="utf-8")
    audio = load_audio(path)
    assert audio.start_utc == datetime(2026, 11, 10, 10, 5, 0, tzinfo=timezone.utc)
    assert "sidecar recorded_start_utc converted to UTC" in audio.transformations


def test_sidecar_disabled(tmp_path: Path) -> None:
    path = _write(tmp_path / "rec.wav", _sine())
    (tmp_path / "rec.wav.meta.json").write_text(json.dumps(_sidecar_payload()), encoding="utf-8")
    audio = load_audio(path, sidecar=False)
    assert audio.start_utc is None
    assert audio.start_utc_uncertainty_ms is None
    assert audio.data_kind == "measured"
    assert not any("sidecar" in t for t in audio.transformations)


def test_sidecar_absent_is_silent(tmp_path: Path) -> None:
    audio = load_audio(_write(tmp_path / "rec.wav", _sine()))
    assert not any("sidecar" in t for t in audio.transformations)


@pytest.mark.parametrize(
    "raw",
    [
        "{not json",
        "[]",
        '{"sample_id": "AUD-1"}',
        '{"recorded_start_utc": "not-a-date"}',
        '{"recorded_start_utc": 1789034400}',
        '{"clock_uncertainty_ms": -5}',
        '{"clock_uncertainty_ms": "200"}',
        '{"data_kind": "banana"}',
    ],
)
def test_malformed_sidecar_is_ignored(tmp_path: Path, raw: str) -> None:
    path = _write(tmp_path / "rec.wav", _sine())
    (tmp_path / "rec.wav.meta.json").write_text(raw, encoding="utf-8")
    audio = load_audio(path)  # must not raise
    assert audio.start_utc is None
    assert audio.start_utc_uncertainty_ms is None
    assert audio.data_kind == "measured"
    assert any(t.startswith("sidecar ignored: ") for t in audio.transformations)


def test_sidecar_partial_failure_ignores_whole_sidecar(tmp_path: Path) -> None:
    path = _write(tmp_path / "rec.wav", _sine())
    payload = _sidecar_payload() | {"data_kind": "banana"}
    (tmp_path / "rec.wav.meta.json").write_text(json.dumps(payload), encoding="utf-8")
    audio = load_audio(path)
    assert audio.start_utc is None  # valid timestamp discarded with the bad sidecar
    assert any(t.startswith("sidecar ignored: ") for t in audio.transformations)
    assert not any("naive" in t for t in audio.transformations)


# --------------------------------------------------------------------------- integrity
@pytest.mark.parametrize("subtype", ["PCM_16", "PCM_24", "FLOAT"])
def test_original_file_bytes_unchanged(tmp_path: Path, subtype: str) -> None:
    path = _write(tmp_path / f"ev_{subtype}.wav", _sine(), subtype=subtype)
    (tmp_path / f"ev_{subtype}.wav.meta.json").write_text(
        json.dumps(_sidecar_payload()), encoding="utf-8"
    )
    before, mtime = _sha256(path), path.stat().st_mtime_ns
    audio = load_audio(path)
    audio_basic_stats(audio)
    assert _sha256(path) == before
    assert path.stat().st_mtime_ns == mtime
    assert audio.source_sha256 is None  # loader never hashes


# --------------------------------------------------------------------------- statistics
def test_basic_stats_on_clipped_sine(tmp_path: Path) -> None:
    clipped = np.clip(_sine(amp=2.0), -1.0, 1.0)
    path = _write(tmp_path / "clipped.wav", clipped, subtype="DOUBLE")
    audio = load_audio(path)
    stats = audio_basic_stats(audio)
    expected_ratio = float(np.mean(np.abs(clipped) >= 0.999))
    assert stats["clipping_ratio"] == pytest.approx(expected_ratio, abs=1e-12)
    assert stats["clipping_ratio"] > 0.2  # a 2x over-driven sine clips ~2/3 of each cycle
    assert stats["peak_abs"] == pytest.approx(1.0, abs=1e-12)
    assert stats["rms"] == pytest.approx(float(np.sqrt(np.mean(clipped ** 2))), abs=1e-12)
    assert abs(stats["dc_offset"]) < 1e-12  # symmetric sine, no DC added
    assert stats["duration_s"] == pytest.approx(DUR_S)
    assert set(stats) == {"rms", "peak_abs", "clipping_ratio", "dc_offset", "duration_s"}


def test_basic_stats_unclipped_sine(tmp_path: Path) -> None:
    audio = load_audio(_write(tmp_path / "clean.wav", _sine(amp=0.2), subtype="DOUBLE"))
    stats = audio_basic_stats(audio)
    assert stats["clipping_ratio"] == 0.0
    assert stats["rms"] == pytest.approx(0.2 / np.sqrt(2.0), rel=1e-3)  # sine RMS = A/sqrt(2)


def test_basic_stats_empty_and_bad_shapes() -> None:
    empty = AudioData(samples=np.zeros(0), sample_rate_hz=float(FS), n_channels_original=1,
                      channel_used="0", duration_s=0.0, source_path="x.wav")
    assert audio_basic_stats(empty) == {"rms": 0.0, "peak_abs": 0.0, "clipping_ratio": 0.0,
                                        "dc_offset": 0.0, "duration_s": 0.0}
    stereo = AudioData(samples=np.zeros((10, 2)), sample_rate_hz=float(FS), n_channels_original=2,
                       channel_used="0", duration_s=1.0, source_path="x.wav")
    with pytest.raises(ValueError, match="1-D"):
        audio_basic_stats(stereo)
    nan_audio = AudioData(samples=np.array([np.nan]), sample_rate_hz=float(FS), n_channels_original=1,
                          channel_used="0", duration_s=1.0, source_path="x.wav")
    with pytest.raises(ValueError, match="non-finite"):
        audio_basic_stats(nan_audio)


# --------------------------------------------------------------------------- ffmpeg
def test_ffmpeg_missing_raises_runtime_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = _write(tmp_path / "in.wav", _sine())
    monkeypatch.setattr(audio_loader.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError, match="ffmpeg not found on PATH"):
        decode_with_ffmpeg(src, tmp_path / "out.wav")


def test_ffmpeg_argument_validation(tmp_path: Path) -> None:
    src = _write(tmp_path / "in.wav", _sine())
    with pytest.raises(ValueError, match="refusing to overwrite"):
        decode_with_ffmpeg(src, src)
    with pytest.raises(ValueError, match=r"\.wav"):
        decode_with_ffmpeg(src, tmp_path / "out.mp3")
    with pytest.raises(ValueError, match="sample_rate"):
        decode_with_ffmpeg(src, tmp_path / "out.wav", sample_rate=0)
    with pytest.raises(FileNotFoundError):
        decode_with_ffmpeg(tmp_path / "missing.mp3", tmp_path / "out.wav")


def test_ffmpeg_command_construction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = _write(tmp_path / "in.wav", _sine())
    out = tmp_path / "work" / "copy.wav"
    seen: dict = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"] = cmd
        seen["kwargs"] = kwargs
        Path(cmd[-1]).write_bytes(b"RIFF....WAVEfake")
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.setattr(audio_loader.shutil, "which", lambda name: "/usr/bin/ffmpeg")
    monkeypatch.setattr(audio_loader.subprocess, "run", fake_run)
    result = decode_with_ffmpeg(src, out, sample_rate=16000)
    assert result == out and out.is_file()
    assert seen["kwargs"] == {"check": True, "capture_output": True}
    cmd = seen["cmd"]
    assert cmd[0] == "/usr/bin/ffmpeg"
    assert "-y" in cmd and "-i" in cmd and str(src) in cmd
    assert cmd[cmd.index("-ar") + 1] == "16000"
    assert cmd[-1] == str(out)
    assert str(src) != cmd[-1]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg binary not installed")
def test_ffmpeg_roundtrip_working_copy(tmp_path: Path) -> None:
    src = _write(tmp_path / "src.wav", _sine(), subtype="PCM_16")
    before = _sha256(src)
    out = decode_with_ffmpeg(src, tmp_path / "copy.wav", sample_rate=16000)
    assert out.is_file() and out != src
    assert _sha256(src) == before  # original untouched
    audio = load_audio(out)
    assert audio.sample_rate_hz == 16000.0
    assert audio.duration_s == pytest.approx(DUR_S, abs=0.05)  # container padding tolerance
    assert audio.bit_depth == 32  # pcm_f32le working copy
