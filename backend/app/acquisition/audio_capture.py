"""Live audio capture from the device's I2S microphone (AUDIO_BLOCK frames).

The reference stream and the audio stream arrive on the same transport, so a
capture runs *during* an active reference session and simply collects the audio
frames the device already sends. Nothing is synthesised: if the microphone is not
wired or I2S failed to start, no audio frames arrive and the capture reports zero
blocks instead of inventing silence.
"""
from __future__ import annotations

import array
import sys
import threading

from app.acquisition.protocol import FMT_INT16, FMT_INT32, AudioBlock


class AudioCaptureUnavailable(RuntimeError):
    """No reference session is running, so there is no device stream to capture."""


class AudioCaptureActive(RuntimeError):
    """A capture is already running."""


def _to_int16(block: AudioBlock) -> bytes:
    """Normalise a block to little-endian int16 mono samples."""
    raw = block.samples_le
    if block.sample_format == FMT_INT16:
        if sys.byteorder == "big":
            samples = array.array("h", raw)
            samples.byteswap()
            return samples.tobytes()
        return raw
    if block.sample_format == FMT_INT32:
        wide = array.array("i")
        wide.frombytes(raw[: len(raw) - (len(raw) % 4)])
        if sys.byteorder == "big":
            wide.byteswap()
        narrow = array.array("h", (max(-32768, min(32767, int(v) >> 16)) for v in wide))
        if sys.byteorder == "big":
            narrow.byteswap()
        return narrow.tobytes()
    raise ValueError(f"unsupported audio sample format {block.sample_format}")


class AudioCapture:
    """Thread-safe accumulator for one audio take."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._chunks: list[bytes] = []
        self._fs_hz = 0
        self._blocks = 0
        self._gaps = 0
        self._next_index: Optional[int] = None
        self._closed = False

    @property
    def active(self) -> bool:
        with self._lock:
            return not self._closed

    def add(self, block: AudioBlock) -> None:
        with self._lock:
            if self._closed:
                return
            try:
                samples = _to_int16(block)
            except ValueError:
                self._gaps += 1
                return
            if not samples:
                return
            if self._fs_hz == 0:
                self._fs_hz = int(block.fs_hz) or 16000
            # A discontinuity means the transport dropped frames; it is recorded,
            # not hidden, so the take can be judged on how complete it is.
            if self._next_index is not None and int(block.sample_index) != self._next_index:
                self._gaps += 1
            self._next_index = int(block.sample_index) + int(block.n_samples)
            self._chunks.append(samples)
            self._blocks += 1

    def finish(self) -> dict:
        """Close the capture and return the take (empty when no audio arrived)."""
        with self._lock:
            self._closed = True
            samples = b"".join(self._chunks)
            fs_hz = self._fs_hz or 16000
            frames = len(samples) // 2
            return {
                "samples": samples,
                "sample_rate_hz": fs_hz,
                "duration_s": frames / float(fs_hz) if fs_hz else 0.0,
                "blocks": self._blocks,
                "gaps": self._gaps,
            }
