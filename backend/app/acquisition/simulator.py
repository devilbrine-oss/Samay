"""Software ESP32 speaking protocol v1 — everything it produces is ``data_kind="synthetic"``.

The simulator exists so the whole reference path (parser → ingestor → processor)
can be tested and demonstrated with **no board and no mains-adjacent hardware**.
It generates the same physical signal model as ``app.synthetic.reference``:
12-bit counts, mid-scale 2048, a sine whose instantaneous frequency follows an
ENF trace (PCHIP interpolation, cumulative-trapezoid phase), 3 % third-harmonic
distortion, Gaussian noise and clipping to 0..4095.

``ticks_us`` follow the device's **true** sample clock
(``fs_hz * (1 + fs_error_ppm * 1e-6)``), unwrapped to 64 bits, so a rate error is
detectable downstream. A simulated device is never a measurement.
"""
from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Iterator, Optional

import numpy as np

from app.acquisition.protocol import (
    FLAG_CLIP, FLAG_OVERRUN, FLAG_RESET, STREAM_REFERENCE, T_REF_BLOCK, encode_heartbeat,
    encode_hello, encode_ref_block,
)
from app.dsp.types import FrequencyTrace
from app.synthetic.audio import _add_harmonic, _interp_f0
from app.synthetic.grid import make_grid_trace

logger = logging.getLogger(__name__)

_DEFAULT_START = datetime(2026, 11, 10, 10, 0, 0, tzinfo=timezone.utc)
HEARTBEAT_EVERY_S = 5.0


@dataclass
class FaultPlan:
    """Faults injected by the simulator. Empty sets/zeroes mean a clean device."""

    drop_blocks: set[int] = field(default_factory=set)          # seq numbers never sent
    duplicate_blocks: set[int] = field(default_factory=set)     # sent twice
    swap_with_next: set[int] = field(default_factory=set)       # sent after seq+1
    corrupt_blocks: set[int] = field(default_factory=set)       # one byte flipped inside the frame
    reset_at_block: Optional[int] = None                        # seq restarts at 0, ticks restart, flag bit 4
    garbage_between_frames: int = 0                             # random bytes inserted between frames
    overrun_blocks: set[int] = field(default_factory=set)       # flag bit 1 set
    chunk_sizes: tuple[int, int] = (1, 512)                     # transport chunking when iterating bytes


class SimulatedDevice:
    """Deterministic (per seed) synthetic device speaking the real wire protocol."""

    def __init__(
        self,
        *,
        f0_trace: Optional[FrequencyTrace] = None,
        duration_s: float = 600.0,
        fs_hz: float = 2000.0,
        block_samples: int = 1000,
        seed: int = 0,
        device_id: str = "SAMAY-SIM-01",
        firmware: str = "sim-0.1",
        faults: Optional[FaultPlan] = None,
        fs_error_ppm: float = 0.0,
        noise_counts: float = 8.0,
        amplitude_counts: float = 1200.0,
        start_utc: Optional[datetime] = None,
    ) -> None:
        if fs_hz < 1000:
            raise ValueError("fs_hz must be >= 1000 for ENF work")
        if block_samples < 1:
            raise ValueError("block_samples must be >= 1")
        if duration_s <= 0:
            raise ValueError("duration_s must be > 0")
        self.fs_hz = float(fs_hz)
        self.block_samples = int(block_samples)
        self.seed = int(seed)
        self.device_id = device_id
        self.firmware = firmware
        self.faults = faults or FaultPlan()
        self.fs_error_ppm = float(fs_error_ppm)
        self.noise_counts = float(noise_counts)
        self.amplitude_counts = float(amplitude_counts)
        self.start_utc = start_utc or _DEFAULT_START
        if self.start_utc.tzinfo is None:
            raise ValueError("start_utc must be timezone-aware")

        trace = f0_trace
        if trace is None:
            trace = make_grid_trace(duration_s, step_s=1.0, seed=self.seed, t0_utc=self.start_utc)
        if trace.t0_utc is None:
            raise ValueError("f0_trace must carry t0_utc")
        self.f0_trace = trace
        self.duration_s = float(min(duration_s, trace.duration_s)) if duration_s else float(trace.duration_s)
        if self.duration_s <= 0:
            raise ValueError("f0_trace has zero duration")

        self.fs_true_hz = self.fs_hz * (1.0 + self.fs_error_ppm * 1e-6)
        self.n_total = int(round(self.duration_s * self.fs_true_hz))
        self._counts = self._build_counts()
        self._blocks = self._build_blocks()
        self.truth = {
            "device_id": device_id,
            "firmware": firmware,
            "data_kind": "synthetic",
            "fs_nominal_hz": self.fs_hz,
            "fs_true_hz": self.fs_true_hz,
            "fs_error_ppm": self.fs_error_ppm,
            "block_samples": self.block_samples,
            "duration_s": self.duration_s,
            "n_blocks": len(self._blocks),
            "n_samples": int(self.n_total),
            "start_utc": self.start_utc,
            "f0_truth_t_s": np.array(trace.t_s, dtype=np.float64, copy=True),
            "f0_truth_hz": np.array(trace.freq_hz, dtype=np.float64, copy=True),
            "dropped_seqs": sorted(self.faults.drop_blocks),
            "duplicated_seqs": sorted(self.faults.duplicate_blocks),
            "corrupted_seqs": sorted(self.faults.corrupt_blocks),
            "swapped_seqs": sorted(self.faults.swap_with_next),
            "reset_at_block": self.faults.reset_at_block,
            "overrun_seqs": sorted(self.faults.overrun_blocks),
        }

    # -- signal ---------------------------------------------------------------
    def _build_counts(self) -> np.ndarray:
        t = np.arange(self.n_total, dtype=np.float64) / self.fs_true_hz
        f0 = _interp_f0(self.f0_trace, t)
        signal = np.zeros(self.n_total, dtype=np.float64)
        _add_harmonic(signal, f0, self.fs_true_hz, 1, 0.0, self.amplitude_counts)
        _add_harmonic(signal, f0, self.fs_true_hz, 3, 0.0, self.amplitude_counts * 0.03)
        if self.noise_counts > 0:
            rng = np.random.default_rng(np.random.SeedSequence(self.seed).spawn(1)[0])
            signal += rng.normal(0.0, self.noise_counts, size=self.n_total)
        counts = np.round(signal + 2048.0)
        np.clip(counts, 0, 4095, out=counts)
        return counts.astype(np.uint16)

    def _build_blocks(self) -> list[dict]:
        """One entry per transmitted block; a simulate reset restarts ``seq`` and ``ticks_us``."""
        blocks: list[dict] = []
        reset_at = self.faults.reset_at_block
        reset_ticks_base: Optional[int] = None
        counter = 0  # monotonic block counter; ``seq`` is what the frame carries
        index = 0
        while index < self.n_total:
            end = min(index + self.block_samples, self.n_total)
            ticks_start = int(round(index / self.fs_true_hz * 1e6))
            ticks_end = int(round((end - 1) / self.fs_true_hz * 1e6))
            flags = 0
            if reset_at is not None and counter >= reset_at:
                if reset_ticks_base is None:
                    reset_ticks_base = ticks_start
                    flags |= FLAG_RESET
                ticks_start -= reset_ticks_base
                ticks_end -= reset_ticks_base
                seq = counter - reset_at
            else:
                seq = counter
            if seq in self.faults.overrun_blocks and not (flags & FLAG_RESET):
                flags |= FLAG_OVERRUN
            blocks.append({
                "seq": seq,
                "sample_index": index,
                "samples": self._counts[index:end],
                "ticks_us_start": ticks_start,
                "ticks_us_end": ticks_end,
                "flags": flags,
            })
            index = end
            counter += 1
        return blocks

    # -- frames ---------------------------------------------------------------
    def hello_frame(self) -> bytes:
        return encode_hello(self.device_id, self.firmware, int(round(self.fs_hz)), 12,
                            self.block_samples, STREAM_REFERENCE)

    def _encode(self, block: dict) -> bytes:
        return encode_ref_block(
            block["seq"], block["sample_index"], block["samples"],
            flags=block["flags"], ticks_us_start=block["ticks_us_start"],
            ticks_us_end=block["ticks_us_end"],
        )

    def frames(self) -> Iterator[bytes]:
        """HELLO, then REF_BLOCK frames with a HEARTBEAT every 5 s of device time (faults applied)."""
        rng = random.Random(self.seed * 7919 + 13)
        yield self.hello_frame()
        next_heartbeat_us = int(HEARTBEAT_EVERY_S * 1e6)
        blocks_sent = 0
        overruns = 0
        pending: Optional[bytes] = None
        for block in self._blocks:
            seq = block["seq"]
            if seq in self.faults.drop_blocks:
                continue
            frame = self._encode(block)
            if seq in self.faults.corrupt_blocks and frame:
                data = bytearray(frame)
                pos = rng.randrange(4, len(data))
                data[pos] ^= 0xFF
                frame = bytes(data)
            if seq in self.faults.swap_with_next:
                # Hold this frame back: the next block is transmitted first.
                pending = frame
                continue
            yield self._maybe_garbage(frame, rng)
            if pending is not None:
                yield self._maybe_garbage(pending, rng)
                pending = None
            if seq in self.faults.duplicate_blocks:
                yield self._maybe_garbage(frame, rng)
            blocks_sent += 1
            if block["flags"] & FLAG_OVERRUN:
                overruns += 1
            if block["ticks_us_end"] >= next_heartbeat_us:
                next_heartbeat_us = block["ticks_us_end"] + int(HEARTBEAT_EVERY_S * 1e6)
                yield encode_heartbeat(int(block["ticks_us_end"] // 1000), blocks_sent, overruns,
                                      int(block["ticks_us_end"]))
        if pending is not None:
            yield self._maybe_garbage(pending, rng)

    def _maybe_garbage(self, frame: bytes, rng: random.Random) -> bytes:
        count = int(self.faults.garbage_between_frames or 0)
        if count <= 0:
            return frame
        return bytes(rng.randrange(256) for _ in range(count)) + frame

    def byte_stream(self) -> Iterator[bytes]:
        """The same bytes, re-chunked per ``FaultPlan.chunk_sizes`` (seeded)."""
        low, high = self.faults.chunk_sizes
        low, high = max(1, int(low)), max(1, int(high))
        rng = random.Random(self.seed * 104729 + 7)
        for frame in self.frames():
            offset = 0
            while offset < len(frame):
                size = rng.randint(low, high)
                yield frame[offset:offset + size]
                offset += size

    def realtime(self, speedup: float = 1.0) -> Iterator[bytes]:
        """Pace frames against wall-clock time (the dashboard's live simulator).

        ``speedup`` compresses the device timeline: 1000 emits a 60 s capture in
        ~60 ms of wall time. Dropped blocks are skipped exactly as in ``frames``.
        """
        if speedup <= 0:
            raise ValueError("speedup must be > 0")
        started = time.monotonic()
        device_s = 0.0
        for frame in self.frames():  # same bytes and faults as byte_stream()
            delay = device_s / speedup - (time.monotonic() - started)
            if delay > 0:
                time.sleep(delay)
            yield frame
            if len(frame) > 40 and frame[3] == T_REF_BLOCK:
                device_s += ((len(frame) - 40) // 2) / self.fs_true_hz

    def sample_counts(self) -> np.ndarray:
        """The raw uint16 counts the device streams (for exact-match tests)."""
        return self._counts
