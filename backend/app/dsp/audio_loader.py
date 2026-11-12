"""Audio evidence loader (CONTRACT v1.0, B3-Q).

Reads a WAV/FLAC (or any libsndfile-supported container) into the internal
:class:`app.dsp.types.AudioData`. The original file is **never** modified,
re-written, re-sampled, normalised or hashed here: Engineer 01 supplies
``evidence_id`` / ``source_sha256`` as arguments, and amplitude scale is preserved
because clipping detection depends on it.

Units and shapes
----------------
* ``samples``: ``np.float64``, mono, shape ``(n,)``, nominal range [-1, 1]
  (float containers may legitimately exceed 1.0 - values are kept as decoded).
* ``sample_rate_hz``: Hz (float). ``duration_s``: seconds (float) = n / fs.
* ``start_utc``: tz-aware UTC ``datetime`` or ``None``.

Validation (all raise ``ValueError`` with an explicit message)
-------------------------------------------------------------
* fs < 1000 Hz, duration < 2 s, non-finite samples (never repaired),
  channel index out of range, unusable ``channel`` argument.
* Digital silence is *allowed* (the quality gate decides later) and is recorded
  in ``transformations``.

``transformations`` lists every operation actually applied, in order, e.g.
``["decoded PCM_24 -> float64", "channel=0"]``.
"""
from __future__ import annotations

import json
import logging
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional, Union

import numpy as np
import soundfile as sf

from app.dsp.types import AudioData, DataKind

logger = logging.getLogger(__name__)


class AudioDecodeError(RuntimeError):
    """The container cannot be decoded completely (mapped to DECODE_FAILURE).

    A truncated file is NOT silently analysed: libsndfile derives the frame count
    from the available bytes, so a cut-off recording would otherwise decode to a
    shorter clip and be examined as if it were complete.
    """


def _declared_container_size(path: Path) -> Optional[int]:
    """Total container size declared by the RIFF header, or None if not RIFF/WAVE."""
    try:
        with open(path, "rb") as handle:
            head = handle.read(12)
    except OSError:
        return None
    if len(head) < 12 or head[:4] != b"RIFF" or head[8:12] != b"WAVE":
        return None
    return int.from_bytes(head[4:8], "little") + 8

# Contract-fixed limits (B3-Q spec / CONTRACTS 2.3). These are NOT tunables:
# app/physics/config.py deliberately has no loader knobs.
MIN_SAMPLE_RATE_HZ: float = 1000.0
MIN_DURATION_S: float = 2.0
CLIPPING_THRESHOLD_RATIO: float = 0.999
MAX_POSSIBLE_AMPLITUDE: float = 1.0

_BIT_DEPTH_BY_SUBTYPE: dict[str, int] = {
    "PCM_16": 16,
    "PCM_24": 24,
    "PCM_32": 32,
    "FLOAT": 32,
    "DOUBLE": 64,
}
_PCM_CONTAINERS: frozenset[str] = frozenset({"WAV", "FLAC"})
_DATA_KINDS: tuple[str, ...] = ("live", "measured", "synthetic", "placeholder")
_SIDECAR_KEYS: tuple[str, ...] = ("recorded_start_utc", "clock_uncertainty_ms", "data_kind")


def _bit_depth_from_subtype(subtype: str) -> Optional[int]:
    """Map a libsndfile subtype to a bit depth, or None when not a plain PCM/float depth."""
    return _BIT_DEPTH_BY_SUBTYPE.get(subtype)


def _parse_utc_timestamp(value: Any) -> tuple[datetime, list[str]]:
    """Parse an ISO-8601 timestamp into tz-aware UTC.

    Naive strings are treated as UTC (with a warning string); non-UTC offsets are
    converted. Raises ValueError for anything that is not a parseable string.
    """
    if not isinstance(value, str):
        raise ValueError("recorded_start_utc must be an ISO-8601 string")
    text = value.strip()
    if not text:
        raise ValueError("recorded_start_utc is empty")
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"recorded_start_utc is not ISO-8601: {value!r}") from exc

    notes: list[str] = []
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
        notes.append("warning: sidecar recorded_start_utc is naive; treated as UTC")
    else:
        if parsed.utcoffset() != timedelta(0):
            notes.append("sidecar recorded_start_utc converted to UTC")
        parsed = parsed.astimezone(timezone.utc)
    return parsed, notes


def _find_sidecar(audio_path: Path) -> Optional[Path]:
    """Return <path>.meta.json, else <stem>.meta.json, else None (first match wins)."""
    for candidate in (
        audio_path.parent / (audio_path.name + ".meta.json"),
        audio_path.parent / (audio_path.stem + ".meta.json"),
    ):
        if candidate.is_file():
            return candidate
    return None


def _read_sidecar(audio_path: Path, transformations: list[str]) -> dict[str, Any]:
    """Read the optional metadata sidecar; never raises.

    A malformed or unreadable sidecar is ignored as a whole and recorded as
    ``"sidecar ignored: <reason>"`` in ``transformations``.
    """
    sidecar_path = _find_sidecar(audio_path)
    if sidecar_path is None:
        return {}
    try:
        payload = json.loads(sidecar_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        transformations.append(f"sidecar ignored: {exc}")
        return {}
    if not isinstance(payload, dict):
        transformations.append("sidecar ignored: top-level JSON is not an object")
        return {}
    if not any(key in payload for key in _SIDECAR_KEYS):
        transformations.append(f"sidecar ignored: none of {', '.join(_SIDECAR_KEYS)} present")
        return {}

    fields: dict[str, Any] = {}
    notes: list[str] = []
    try:
        start = payload.get("recorded_start_utc")
        if start is not None:
            start_utc, notes = _parse_utc_timestamp(start)
            fields["start_utc"] = start_utc
        uncertainty = payload.get("clock_uncertainty_ms")
        if uncertainty is not None:
            if isinstance(uncertainty, bool) or not isinstance(uncertainty, (int, float)):
                raise ValueError("clock_uncertainty_ms must be a number")
            uncertainty = float(uncertainty)
            if not np.isfinite(uncertainty) or uncertainty < 0.0:
                raise ValueError("clock_uncertainty_ms must be finite and >= 0")
            fields["start_utc_uncertainty_ms"] = uncertainty
        data_kind = payload.get("data_kind")
        if data_kind is not None:
            if data_kind not in _DATA_KINDS:
                raise ValueError(f"data_kind must be one of {', '.join(_DATA_KINDS)}")
            fields["data_kind"] = data_kind
    except (TypeError, ValueError) as exc:
        transformations.append(f"sidecar ignored: {exc}")
        return {}
    transformations.extend(notes)
    return fields


def load_audio(
    path: Union[str, Path],
    *,
    channel: Union[int, str] = 0,
    evidence_id: Optional[str] = None,
    source_sha256: Optional[str] = None,
    sidecar: bool = True,
) -> AudioData:
    """Decode an audio file into a validated mono float64 trace.

    Args:
        path: audio file (WAV/FLAC preferred; any libsndfile-readable container).
        channel: integer channel index (0-based, no negative indexing) or "mean".
        evidence_id: opaque id supplied by Engineer 01; never computed here.
        source_sha256: hash supplied by Engineer 01; this function never hashes.
        sidecar: read ``<path>.meta.json`` / ``<stem>.meta.json`` when present.

    Returns:
        AudioData with ``samples`` float64 mono ``(n,)``, raw amplitude scale,
        ``transformations`` describing every operation applied.

    Raises:
        FileNotFoundError: path does not exist.
        ValueError: path is not a file, fs < 1000 Hz, fewer than 2*fs samples,
            non-finite samples, or an invalid channel argument.
        soundfile.LibsndfileError: the container could not be decoded (propagated;
            services map it to the DECODE_FAILURE reason code).
    """
    src = Path(path)
    if not src.exists():
        raise FileNotFoundError(f"audio file not found: {src}")
    if not src.is_file():
        raise ValueError(f"audio path is not a file: {src}")

    declared = _declared_container_size(src)
    if declared is not None and src.stat().st_size < declared:
        raise AudioDecodeError(
            f"truncated audio container: {src.stat().st_size} of {declared} bytes present"
        )

    info = sf.info(str(src))
    if float(info.samplerate) < MIN_SAMPLE_RATE_HZ:
        raise ValueError("sample rate too low for ENF harmonics")

    data, sample_rate = sf.read(str(src), dtype="float64", always_2d=True)
    data = np.asarray(data, dtype=np.float64)
    fs = float(sample_rate)
    n_frames, n_channels = (int(data.shape[0]), int(data.shape[1]))

    transformations: list[str] = [f"decoded {info.subtype} -> float64"]

    n_bad = int(np.count_nonzero(~np.isfinite(data)))
    if n_bad:
        raise ValueError(
            f"audio contains {n_bad} non-finite sample(s) out of {data.size}; "
            "refusing to repair or interpolate"
        )
    if n_frames < MIN_DURATION_S * fs:
        raise ValueError(
            f"audio too short for ENF analysis: {n_frames} samples at {fs:g} Hz "
            f"({n_frames / fs:.3f} s), need at least {MIN_DURATION_S:g} s"
        )

    if isinstance(channel, str):
        if channel != "mean":
            raise ValueError(f"channel must be an int index or 'mean', got {channel!r}")
        samples = data.mean(axis=1)
        channel_used = "mean"
        transformations.append("channel=mean")
    elif isinstance(channel, (int, np.integer)) and not isinstance(channel, bool):
        index = int(channel)
        if index < 0 or index >= n_channels:
            raise ValueError(f"channel {index} out of range for {n_channels}-channel audio")
        samples = data[:, index]
        channel_used = str(index)
        transformations.append(f"channel={index}")
    else:
        raise ValueError(f"channel must be an int index or 'mean', got {channel!r}")

    samples = np.ascontiguousarray(samples, dtype=np.float64)
    if not bool(np.any(samples)):
        transformations.append("warning: digital silence")
        logger.warning("digital silence in %s (channel=%s)", src.name, channel_used)

    sidecar_fields = _read_sidecar(src, transformations) if sidecar else {}
    data_kind: DataKind = sidecar_fields.get("data_kind", "measured")

    audio = AudioData(
        samples=samples,
        sample_rate_hz=fs,
        n_channels_original=n_channels,
        channel_used=channel_used,
        duration_s=float(n_frames / fs),
        source_path=str(src.resolve()),
        source_sha256=source_sha256,
        evidence_id=evidence_id,
        start_utc=sidecar_fields.get("start_utc"),
        start_utc_uncertainty_ms=sidecar_fields.get("start_utc_uncertainty_ms"),
        bit_depth=_bit_depth_from_subtype(info.subtype),
        codec="PCM_WAV" if info.format in _PCM_CONTAINERS else info.subtype,
        data_kind=data_kind,
        transformations=transformations,
    )
    logger.debug(
        "loaded %s: %s %s, %d ch, %.1f Hz, %.3f s",
        src.name, info.format, info.subtype, n_channels, fs, audio.duration_s,
    )
    return audio


def audio_basic_stats(audio: AudioData) -> dict[str, float]:
    """Cheap descriptive statistics of the decoded audio (O(n), vectorised).

    ``clipping_ratio`` is the fraction of samples with
    ``|x| >= 0.999 * MAX_POSSIBLE_AMPLITUDE`` where ``MAX_POSSIBLE_AMPLITUDE``
    is 1.0: libsndfile scales every PCM container to [-1, 1) and float
    containers are already in nominal units, so 1.0 is the full-scale reference
    for both (float samples above 1.0 simply count as clipped).

    Returns:
        dict with keys "rms", "peak_abs", "clipping_ratio", "dc_offset",
        "duration_s" (all floats). Empty or constant-zero audio yields zeros
        without any division by zero.

    Raises:
        ValueError: samples are not 1-D, or contain non-finite values.
    """
    samples = np.asarray(audio.samples, dtype=np.float64)
    if samples.ndim != 1:
        raise ValueError(f"AudioData.samples must be 1-D mono, got shape {samples.shape}")
    n = int(samples.shape[0])
    if n == 0:
        return {"rms": 0.0, "peak_abs": 0.0, "clipping_ratio": 0.0, "dc_offset": 0.0,
                "duration_s": float(audio.duration_s)}
    n_bad = int(np.count_nonzero(~np.isfinite(samples)))
    if n_bad:
        raise ValueError(f"audio_basic_stats: {n_bad} non-finite sample(s); load_audio rejects these")
    magnitude = np.abs(samples)
    return {
        "rms": float(np.sqrt(np.mean(np.square(samples)))),
        "peak_abs": float(np.max(magnitude)),
        "clipping_ratio": float(
            np.count_nonzero(magnitude >= CLIPPING_THRESHOLD_RATIO * MAX_POSSIBLE_AMPLITUDE) / n
        ),
        "dc_offset": float(np.mean(samples)),
        "duration_s": float(audio.duration_s),
    }


def decode_with_ffmpeg(
    path: Union[str, Path],
    out_wav_path: Union[str, Path],
    *,
    sample_rate: Optional[int] = None,
) -> Path:
    """Write a decoded WAV working copy of a non-libsndfile input (MP3/AAC/...).

    Requires the ``ffmpeg`` binary on PATH; this is an explicit, offline,
    user-initiated conversion - it is never called by :func:`load_audio`.
    The original file is only read (``-i``); the output is a separate WAV
    (float32 PCM, so no re-quantisation of the decoded amplitude).

    Args:
        path: source audio file.
        out_wav_path: destination ``.wav`` working copy (must differ from path).
        sample_rate: optional resampling rate in Hz for the working copy.

    Returns:
        Path to the written working copy.

    Raises:
        FileNotFoundError: source does not exist.
        ValueError: bad arguments (same file, non-.wav output, bad sample_rate).
        RuntimeError: ffmpeg is not installed, failed, or produced no output.
    """
    src = Path(path)
    out = Path(out_wav_path)
    if not src.exists():
        raise FileNotFoundError(f"audio file not found: {src}")
    if not src.is_file():
        raise ValueError(f"audio path is not a file: {src}")
    if out.suffix.lower() != ".wav":
        raise ValueError(f"out_wav_path must end in .wav, got {out}")
    if src.resolve() == out.resolve():
        raise ValueError("refusing to overwrite the original audio file; choose a working copy path")
    if sample_rate is not None:
        if isinstance(sample_rate, bool) or not isinstance(sample_rate, (int, np.integer)):
            raise ValueError(f"sample_rate must be an int, got {sample_rate!r}")
        if int(sample_rate) <= 0:
            raise ValueError(f"sample_rate must be > 0, got {sample_rate}")

    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise RuntimeError(
            "ffmpeg not found on PATH; cannot decode this container. "
            "Install ffmpeg or provide a WAV/FLAC file."
        )
    out.parent.mkdir(parents=True, exist_ok=True)
    command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
               "-i", str(src), "-vn", "-map", "0:a:0"]
    if sample_rate is not None:
        command += ["-ar", str(int(sample_rate))]
    command += ["-c:a", "pcm_f32le", str(out)]
    try:
        subprocess.run(command, check=True, capture_output=True)
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or b"").decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"ffmpeg failed to decode {src}: {detail}") from exc
    if not out.is_file() or out.stat().st_size == 0:
        raise RuntimeError(f"ffmpeg produced no output at {out}")
    logger.info("decoded working copy %s -> %s (original untouched)", src.name, out)
    return out
