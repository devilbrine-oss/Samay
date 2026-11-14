"""Turn decoded ``RefBlock`` frames into the on-disk reference session of CONTRACTS §3.1.

Rules that matter scientifically:

* **Gaps are never filled.** A missing ``seq`` is simply absent; ``sample_index``
  comes from the block itself so the jump stays visible, and the loss is counted.
* **Nothing is reordered.** A late block (``seq`` below the last written one) is
  dropped and counted, never inserted retroactively.
* **Duplicates are dropped**, not overwritten.
* The files are flushed after every block and fsync'ed every ~2 s or 50 blocks,
  so a crash loses at most the last few blocks and the directory still loads.

The anchor is an **arrival-time estimate** (the host timestamp of the first block
minus that block's duration). The processor refines it by regression over the
device clock and reports the uncertainty; the manifest does not claim precision.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from app.acquisition.protocol import FLAG_OVERRUN, FLAG_RESET, RefBlock

logger = logging.getLogger(__name__)

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
FSYNC_EVERY_BLOCKS = 50
FSYNC_EVERY_S = 2.0


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _from_ns(ns: int) -> datetime:
    return _EPOCH + timedelta(microseconds=int(ns) // 1000)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile("w", dir=path.parent, suffix=".tmp", delete=False,
                                         encoding="utf-8") as handle:
            tmp = handle.name
            json.dump(payload, handle, indent=2, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        tmp = None
    finally:
        if tmp is not None and os.path.exists(tmp):
            os.unlink(tmp)


@dataclass
class IngestStats:
    """Counters for one ingestor. ``*_lost`` and ``*_dropped`` are never zero-filled silently."""

    blocks_written: int = 0
    samples_written: int = 0
    blocks_lost: int = 0
    samples_lost: int = 0
    duplicates_dropped: int = 0
    out_of_order_dropped: int = 0
    resets: int = 0
    overrun_blocks: int = 0
    ticks_backwards: int = 0
    first_seq: Optional[int] = None
    last_seq: Optional[int] = None
    rejected_blocks: int = 0


class ReferenceIngestor:
    """Writes one reference session directory. Thread-safe (one lock around ``handle_block``)."""

    def __init__(
        self,
        session_dir: Path,
        *,
        session_id: str,
        device_id: str,
        firmware_version: str,
        fs_nominal_hz: float,
        block_samples: int,
        adc_bits: int = 12,
        data_kind: str = "measured",
        measurement_interface: str = "MODEL-TO-BE-RECORDED",
        calibration_id: str = "CAL-TO-BE-ASSIGNED",
        clock_sync_source: str = "manual",
        clock_uncertainty_ms: float = 50.0,
        notes: str = "",
        now: Optional[datetime] = None,
    ) -> None:
        self.session_dir = Path(session_dir)
        self.session_id = session_id
        self.device_id = device_id
        self.firmware_version = firmware_version
        self.fs_nominal_hz = float(fs_nominal_hz)
        self.block_samples = int(block_samples)
        self.adc_bits = int(adc_bits)
        if self.fs_nominal_hz <= 0:
            raise ValueError("fs_nominal_hz must be > 0")
        if self.block_samples <= 0:
            raise ValueError("block_samples must be > 0")
        if not (1 <= self.adc_bits <= 16):
            raise ValueError("adc_bits must be in 1..16")

        for name in ("manifest.json", "blocks.jsonl", "samples.bin"):
            if (self.session_dir / name).exists():
                raise FileExistsError(f"{self.session_dir} already contains a reference session ({name})")
        self.session_dir.mkdir(parents=True, exist_ok=True)

        self._lock = threading.RLock()
        self._stats = IngestStats()
        self._closed = False
        self._last_seq: Optional[int] = None
        self._last_sample_index_end: Optional[int] = None
        self._last_ticks_end: Optional[int] = None
        self._offset_samples = 0
        self._max_counts = (1 << self.adc_bits) - 1
        self._since_fsync = 0
        self._last_fsync = time.monotonic()
        self._first_host_utc: Optional[datetime] = None

        self._samples_fh = (self.session_dir / "samples.bin").open("ab")
        self._blocks_fh = (self.session_dir / "blocks.jsonl").open("a", encoding="utf-8", buffering=1)

        self._start_utc = now or datetime.now(timezone.utc)
        self._manifest = {
            "session_id": session_id,
            "device_id": device_id,
            "firmware_version": firmware_version,
            "measurement_interface": measurement_interface,
            "calibration_id": calibration_id,
            "data_kind": data_kind,
            "sample_dtype": "uint16_le",
            "adc_bits": self.adc_bits,
            "fs_nominal_hz": self.fs_nominal_hz,
            "start_utc": _iso(self._start_utc),
            "end_utc": None,
            "clock_sync_source": clock_sync_source,
            "clock_uncertainty_ms": float(clock_uncertainty_ms),
            "anchor_sample_index": 0,
            "anchor_utc": _iso(self._start_utc),
            "raw_file_sha256": None,
            "notes": notes,
        }
        _write_json_atomic(self.session_dir / "manifest.json", self._manifest)

    # -- properties -----------------------------------------------------------
    @property
    def stats(self) -> IngestStats:
        with self._lock:
            return IngestStats(**asdict(self._stats))

    @property
    def closed(self) -> bool:
        return self._closed

    # -- ingestion ------------------------------------------------------------
    def _reject_reason(self, blk: RefBlock, n_samples: int) -> Optional[str]:
        if n_samples <= 0:
            return "empty block"
        if blk.n_samples != n_samples:
            return "n_samples does not match the payload length"
        if n_samples > 4 * self.block_samples:
            return "block far larger than the configured block size"
        samples = blk.samples()
        if samples and max(samples) > self._max_counts:
            return f"sample exceeds the {self.adc_bits}-bit range"
        return None

    def handle_block(self, blk: RefBlock, *, host_utc_ns: int, host_monotonic_ns: int) -> str:
        """Ingest one block. Returns ``written``/``duplicate``/``out_of_order``/``rejected``."""
        with self._lock:
            if self._closed:
                raise RuntimeError("ingestor is closed")
            samples = blk.samples()
            reason = self._reject_reason(blk, len(samples))
            if reason is not None:
                self._stats.rejected_blocks += 1
                self._stats.blocks_lost += 1
                logger.warning("rejected block seq=%s: %s", blk.seq, reason)
                return "rejected"

            if self._last_seq is not None:
                if blk.seq == self._last_seq:
                    self._stats.duplicates_dropped += 1
                    return "duplicate"
                reset = bool(blk.flags & FLAG_RESET) or (blk.seq == 0 and self._last_seq > 0)
                if blk.seq < self._last_seq and not reset:
                    self._stats.out_of_order_dropped += 1
                    return "out_of_order"
                if reset:
                    self._stats.resets += 1
                    blk = RefBlock(blk.seq, blk.sample_index, blk.n_samples, blk.flags | FLAG_RESET,
                                   blk.ticks_us_start, blk.ticks_us_end, blk.samples_le)
                elif blk.seq > self._last_seq + 1:
                    missing = blk.seq - self._last_seq - 1
                    self._stats.blocks_lost += missing
                    if self._last_sample_index_end is not None:
                        gap_samples = blk.sample_index - self._last_sample_index_end
                        self._stats.samples_lost += max(0, gap_samples)

            flags = blk.flags
            if flags & FLAG_OVERRUN:
                self._stats.overrun_blocks += 1
            if self._last_ticks_end is not None and blk.ticks_us_start < self._last_ticks_end:
                self._stats.ticks_backwards += 1

            host_utc = _from_ns(host_utc_ns)
            if self._stats.first_seq is None:
                self._stats.first_seq = blk.seq
                self._first_host_utc = host_utc
                duration = timedelta(seconds=blk.n_samples / self.fs_nominal_hz)
                self._manifest["anchor_sample_index"] = int(blk.sample_index)
                self._manifest["anchor_utc"] = _iso(host_utc - duration)

            self._samples_fh.write(blk.samples_le)
            self._samples_fh.flush()  # visible to the OS immediately; fsync is periodic
            record = {
                "seq": int(blk.seq),
                "sample_index": int(blk.sample_index),
                "n_samples": int(blk.n_samples),
                "ticks_us_start": None if blk.ticks_us_start is None else int(blk.ticks_us_start),
                "ticks_us_end": None if blk.ticks_us_end is None else int(blk.ticks_us_end),
                "host_utc_ns": int(host_utc_ns),
                "host_monotonic_ns": int(host_monotonic_ns),
                "flags": int(flags),
                "offset_samples": int(self._offset_samples),
            }
            self._blocks_fh.write(json.dumps(record, separators=(",", ":")) + "\n")

            self._offset_samples += blk.n_samples
            self._stats.blocks_written += 1
            self._stats.samples_written += blk.n_samples
            self._stats.last_seq = blk.seq
            self._last_seq = blk.seq
            self._last_sample_index_end = blk.sample_index + blk.n_samples
            self._last_ticks_end = blk.ticks_us_end

            self._since_fsync += 1
            if (self._since_fsync >= FSYNC_EVERY_BLOCKS
                    or (time.monotonic() - self._last_fsync) >= FSYNC_EVERY_S):
                self._fsync()
            return "written"

    def _fsync(self) -> None:
        for handle in (self._samples_fh, self._blocks_fh):
            try:
                handle.flush()
                os.fsync(handle.fileno())
            except (OSError, ValueError):  # pragma: no cover - fsync is best effort
                logger.debug("fsync failed for %s", handle, exc_info=True)
        self._since_fsync = 0
        self._last_fsync = time.monotonic()

    def close(self, *, end_utc: Optional[datetime] = None) -> IngestStats:
        """Flush, close and rewrite the manifest with the final facts. Idempotent."""
        with self._lock:
            if self._closed:
                return self.stats
            self._samples_fh.flush()
            self._blocks_fh.flush()
            self._fsync()
            self._samples_fh.close()
            self._blocks_fh.close()
            self._closed = True

            if end_utc is None:
                last_ns = None
                try:
                    with (self.session_dir / "blocks.jsonl").open("r", encoding="utf-8") as handle:
                        for line in handle:
                            if line.strip():
                                last_ns = json.loads(line).get("host_utc_ns")
                except OSError:  # pragma: no cover
                    last_ns = None
                end_utc = _from_ns(last_ns) if last_ns else self._start_utc
            self._manifest["end_utc"] = _iso(end_utc)
            self._manifest["raw_file_sha256"] = _sha256_file(self.session_dir / "samples.bin")
            self._manifest["ingest"] = asdict(self._stats)
            _write_json_atomic(self.session_dir / "manifest.json", self._manifest)
            return self.stats

    def __enter__(self) -> "ReferenceIngestor":
        return self

    def __exit__(self, *exc_info) -> None:
        if not self._closed:
            self.close()
