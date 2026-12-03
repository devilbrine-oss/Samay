"""Evidence intake validation (CONTRACT v1.1 §2 / batch E2).

Everything a client supplies is hostile until proven otherwise: the file name,
the extension, the bytes. This module never builds a path from a client string —
it only *sanitises a display name* and *validates an extension*.

``probe_audio`` reads the stream header for the real format and refuses anything
that is unreadable, too short to carry ENF, or sampled too slowly to reach the
100–200 Hz harmonic band. It never decodes the whole file.
"""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

import soundfile as sf

from app.dsp.audio_loader import decode_with_ffmpeg

MAX_UPLOAD_BYTES = 200 * 1024 * 1024
ALLOWED_EXTENSIONS = {".wav", ".flac"}
MIN_DURATION_S = 1.0
MIN_SAMPLE_RATE_HZ = 1000.0
MAX_NAME_LEN = 80

_NAME_SAFE = re.compile(r"[^A-Za-z0-9._-]+")
_EXT_SAFE = re.compile(r"[^A-Za-z0-9]")

_STATUS = {
    "UNSUPPORTED_AUDIO": 400,
    "DECODE_FAILURE": 400,
    "FILE_TOO_LARGE": 413,
    "CONSENT_REQUIRED": 400,
    "EVIDENCE_NOT_FOUND": 404,
    "INTEGRITY_FAILURE": 409,
    "INVALID_REQUEST": 400,
}

_SUBTYPE_BITS = {
    "PCM_S8": 8, "PCM_U8": 8, "PCM_16": 16, "PCM_24": 24, "PCM_32": 32,
    "FLOAT": 32, "DOUBLE": 64,
}


class EvidenceError(Exception):
    """Typed evidence failure; ``status_code`` is what the API must return."""

    def __init__(self, code: str, message: str | None = None, status_code: int | None = None):
        self.code = code
        self.message = message or code.replace("_", " ").lower()
        self.status_code = status_code if status_code is not None else _STATUS.get(code, 400)
        super().__init__(self.message)


def sanitize_filename(name: str) -> str:
    """A safe *display* file name: no directories, no leading dots, ASCII, ≤ 80 chars.

    The result is never used as a path component without further checks; it only
    labels the stored original/working copy. ``../../evil.wav`` becomes
    ``evil.wav``; an empty or all-symbol name becomes ``audio``.
    """
    raw = str(name or "").replace("\\", "/")
    base = raw.rsplit("/", 1)[-1]  # never keep a directory part
    stem, ext = os.path.splitext(base)
    stem = _NAME_SAFE.sub("_", stem).lstrip("._-")[: MAX_NAME_LEN]
    ext = "." + _EXT_SAFE.sub("", ext.lower().lstrip("."))[:8] if ext else ""
    if not ext:
        ext = ""
    out = f"{stem}{ext}"[:MAX_NAME_LEN]
    return out or "audio"


def validate_extension(name: str) -> str:
    """Return the lowercase extension, or raise ``UNSUPPORTED_AUDIO``."""
    ext = Path(str(name or "")).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise EvidenceError(
            "UNSUPPORTED_AUDIO",
            f"unsupported audio extension {ext or '(none)'!r}; allowed: {sorted(ALLOWED_EXTENSIONS)}",
        )
    return ext


def probe_audio(path: Path) -> dict:
    """Read the header and describe the audio (no full decode).

    Returns:
        ``{"codec", "sample_rate_hz", "n_channels", "duration_s", "bit_depth"}``

    Raises:
        EvidenceError: ``DECODE_FAILURE`` for unreadable/empty/< 1 s/< 1000 Hz files.
    """
    path = Path(path)
    try:
        if path.stat().st_size <= 0:
            raise EvidenceError("DECODE_FAILURE", "audio file is empty")
        info = sf.info(str(path))
    except EvidenceError:
        raise
    except Exception as exc:  # noqa: BLE001 - libsndfile raises several types
        # The extension promised WAV/FLAC but libsndfile cannot read the stream
        # (MPEG audio in a WAV wrapper, an exotic PCM layout). When ffmpeg is
        # installed, probe a decoded copy instead of rejecting a usable file.
        try:
            with tempfile.TemporaryDirectory() as probe_dir:
                decoded = Path(probe_dir) / "probe.wav"
                decode_with_ffmpeg(path, decoded)
                info = sf.info(str(decoded))
        except Exception:  # noqa: BLE001 - still undecodable
            raise EvidenceError(
                "DECODE_FAILURE", f"audio is not decodable: {type(exc).__name__}"
            ) from exc

    duration = float(info.frames) / float(info.samplerate) if info.samplerate else 0.0
    if int(info.frames) <= 0 or duration <= 0.0:
        raise EvidenceError("DECODE_FAILURE", "audio contains no samples")
    if duration < MIN_DURATION_S:
        raise EvidenceError("DECODE_FAILURE", f"audio is shorter than {MIN_DURATION_S:g} s")
    if float(info.samplerate) < MIN_SAMPLE_RATE_HZ:
        raise EvidenceError("DECODE_FAILURE", "sample rate too low for ENF harmonics")
    return {
        "codec": str(info.subtype),
        "sample_rate_hz": float(info.samplerate),
        "n_channels": int(info.channels),
        "duration_s": duration,
        "bit_depth": _SUBTYPE_BITS.get(str(info.subtype).upper()),
    }
