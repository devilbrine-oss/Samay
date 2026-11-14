"""Audio block capture: lost blocks start a new WAV segment, never silence (batch E3-Q).

Policy: an audio gap is a **separate file**. Concatenating across a loss (or
filling it with silence) would fabricate continuous time, so the ingestor closes
the current WAV and opens ``<base>_part2.wav`` instead. ``segments.json`` records
where every part starts and why the previous one ended.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

import numpy as np
import soundfile as sf

from app.acquisition.protocol import FMT_INT16, FMT_INT32, AudioBlock, FLAG_RESET

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.evidence.service import EvidenceService

logger = logging.getLogger(__name__)

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


@dataclass
class SegmentInfo:
    index: int
    path: str
    first_seq: int
    first_sample_index: int
    host_utc: str
    n_samples: int
    gap_reason: Optional[str] = None


@dataclass
class _OpenSegment:
    index: int
    path: Path
    handle: Any
    first_seq: int
    first_sample_index: int
    host_utc: datetime
    gap_reason: Optional[str] = None
    n_samples: int = 0


class AudioIngestor:
    """Writes WAV segments from ``AudioBlock`` frames. Thread-safe (one lock)."""

    def __init__(self, out_dir: Path, *, fs_hz: float, sample_format: int, device_id: str,
                 base_name: str = "audio") -> None:
        if sample_format not in (FMT_INT16, FMT_INT32):
            raise ValueError("sample_format must be FMT_INT16 or FMT_INT32")
        self.out_dir = Path(out_dir)
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.fs_hz = float(fs_hz)
        self.sample_format = int(sample_format)
        self.device_id = device_id
        self.base_name = base_name
        self._lock = threading.RLock()
        self._segments: list[SegmentInfo] = []
        self._open: Optional[_OpenSegment] = None
        self._last_seq: Optional[int] = None
        self._last_sample_index_end: Optional[int] = None
        self._finished = False
        self._write_segments_json()

    # -- helpers --------------------------------------------------------------
    def _path_for(self, index: int) -> Path:
        suffix = "" if index == 1 else f"_part{index}"
        return self.out_dir / f"{self.base_name}{suffix}.wav"

    def _subtype(self) -> str:
        return "PCM_16" if self.sample_format == FMT_INT16 else "PCM_24"

    def _samples(self, blk: AudioBlock) -> np.ndarray:
        """Integer samples for libsndfile, which stores integer arrays without rescaling.

        The INMP441 sends 24-bit data left-justified inside an int32 slot. Writing
        that int32 array as ``PCM_24`` makes libsndfile keep the top 24 bits — exactly
        the ``>> 8`` conversion the spec describes — so we pass the samples through
        untouched instead of shifting twice.
        """
        if self.sample_format == FMT_INT16:
            return np.frombuffer(blk.samples_le, dtype="<i2").copy()
        return np.frombuffer(blk.samples_le, dtype="<i4").copy()

    def _write_segments_json(self) -> None:
        payload = {"device_id": self.device_id, "fs_hz": self.fs_hz,
                   "sample_format": self.sample_format, "segments": [asdict(s) for s in self._segments]}
        tmp = self.out_dir / "segments.json.tmp"
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.out_dir / "segments.json")

    def _open_segment(self, blk: AudioBlock, host_utc: datetime, gap_reason: Optional[str]) -> _OpenSegment:
        index = len(self._segments) + 1
        path = self._path_for(index)
        handle = sf.SoundFile(str(path), mode="w", samplerate=int(round(self.fs_hz)),
                              channels=1, subtype=self._subtype())
        segment = _OpenSegment(index=index, path=path, handle=handle, first_seq=blk.seq,
                               first_sample_index=blk.sample_index, host_utc=host_utc,
                               gap_reason=gap_reason)
        self._open = segment
        return segment

    def _close_segment(self) -> None:
        if self._open is None:
            return
        self._open.handle.flush()
        self._open.handle.close()
        self._segments.append(SegmentInfo(
            index=self._open.index, path=self._open.path.name, first_seq=self._open.first_seq,
            first_sample_index=self._open.first_sample_index,
            host_utc=self._open.host_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            n_samples=self._open.n_samples, gap_reason=self._open.gap_reason,
        ))
        self._open = None
        self._write_segments_json()

    # -- public API -----------------------------------------------------------
    def add_block(self, blk: AudioBlock, *, host_utc_ns: int) -> None:
        with self._lock:
            if self._finished:
                raise RuntimeError("audio ingestor is finished")
            if blk.n_samples <= 0:
                return
            host_utc = _EPOCH + timedelta(microseconds=int(host_utc_ns) // 1000)
            gap_reason: Optional[str] = None
            if self._last_seq is not None:
                if blk.seq == self._last_seq:
                    return  # duplicate
                if blk.seq < self._last_seq and not (blk.flags & FLAG_RESET):
                    return  # out of order, never reordered after the fact
                if blk.flags & FLAG_RESET:
                    gap_reason = "device reset"
                elif blk.seq > self._last_seq + 1:
                    gap_reason = f"lost {blk.seq - self._last_seq - 1} audio block(s) (sequence gap)"
            if gap_reason is not None or self._open is None:
                self._close_segment()
                self._open_segment(blk, host_utc, gap_reason)
            assert self._open is not None
            self._open.handle.write(self._samples(blk))
            self._open.n_samples += int(blk.n_samples)
            self._last_seq = blk.seq
            self._last_sample_index_end = blk.sample_index + blk.n_samples

    def finish(self) -> list[Path]:
        """Close the open segment and return every written WAV path."""
        with self._lock:
            self._close_segment()
            self._finished = True
            self._write_segments_json()
            return [self.out_dir / s.path for s in self._segments]

    def register_with_evidence(self, service: "EvidenceService", *, consent_recorded: bool,
                               **kwargs: Any) -> list[str]:
        """Register every segment as evidence (arrival-time start, 500 ms clock uncertainty)."""
        paths = self.finish()
        evidence_ids: list[str] = []
        recording = kwargs.pop("recording_start_utc", None)
        clock_uncertainty_ms = kwargs.pop("clock_uncertainty_ms", 500.0)
        recorder_device = kwargs.pop("recorder_device", self.device_id)
        data_kind = kwargs.pop("data_kind", "measured")
        transformations = kwargs.pop(
            "known_transformations",
            ["i2s_int32_to_pcm24"] if self.sample_format == FMT_INT32 else [],
        )
        for segment, path in zip(self._segments, paths):
            start = recording or datetime.fromisoformat(segment.host_utc.replace("Z", "+00:00"))
            manifest = service.ingest_existing_file(
                path,
                consent_recorded=consent_recorded,
                recording_start_utc=start,
                clock_uncertainty_ms=clock_uncertainty_ms,
                recorder_device=recorder_device,
                data_kind=data_kind,
                known_transformations=list(transformations),
                **kwargs,
            )
            evidence_ids.append(manifest.evidence_id)
        return evidence_ids
