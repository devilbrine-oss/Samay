"""Live device health and latest-frequency readout (batch E3-Q).

The monitor never invents data:

* ``connected`` is false once no frame has arrived for 5 s (injectable clock), and
  a stale device reports **no** frequency — a held-over number would be a lie.
* The latest frequency comes from the last contiguous ≥ 5 s of raw counts, is
  reported with the device's own ``data_kind``, and is suppressed when the
  amplitude is too low to trust.
"""
from __future__ import annotations

import logging
import threading
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

import numpy as np
from scipy import signal, stats

from app.acquisition.protocol import FLAG_OVERRUN, FLAG_RESET, Heartbeat, Hello, RefBlock
from app.dsp.reference_processor import zero_crossing_frequency
from app.physics.config import ReferenceConfig
from app.schemas.platform import DeviceStatus, ReferenceLatest
from app.schemas.science import DataKind

logger = logging.getLogger(__name__)

STALE_AFTER_S = 5.0
WINDOW_S = 12.0
MIN_CONTIGUOUS_S = 5.0
MEDIAN_WINDOW_S = 10.0
FS_PPM_WARN = 500.0


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _from_ns(ns: int) -> datetime:
    return datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=int(ns) // 1000)


class DeviceMonitor:
    """Thread-safe status/health/latest-frequency tracker for one device."""

    def __init__(
        self,
        *,
        clock: Callable[[], datetime] = utcnow,
        fs_nominal_hz: float = 2000.0,
        nominal_hz: float = 50.0,
        data_kind: DataKind = "measured",
        max_slope_blocks: int = 200,
    ) -> None:
        self._clock = clock
        self._fs_nominal = float(fs_nominal_hz)
        self._nominal_hz = float(nominal_hz)
        self._data_kind: DataKind = data_kind
        self._max_slope_blocks = int(max_slope_blocks)
        self._lock = threading.RLock()

        self._device_id: Optional[str] = None
        self._firmware: Optional[str] = None
        self._adc_bits = 12
        self._block_samples: Optional[int] = None
        self._last_frame: Optional[datetime] = None
        self._last_block: Optional[datetime] = None
        self._blocks_received = 0
        self._blocks_dropped = 0
        self._crc_errors = 0
        self._last_seq: Optional[int] = None
        self._overruns = 0
        self._resets = 0
        self._clipped_blocks = 0
        self._hb_uptime_ms: Optional[int] = None
        self._gaps_in_window = False
        self._last_gap_at_sample: Optional[int] = None

        self._slope: deque[tuple[int, int]] = deque(maxlen=self._max_slope_blocks)
        self._samples: deque[int] = deque()
        self._cap = int(WINDOW_S * self._fs_nominal)

    # -- ingestion ------------------------------------------------------------
    def on_hello(self, h: Hello, data_kind: Optional[DataKind] = None) -> None:
        with self._lock:
            self._device_id = h.device_id
            self._firmware = h.firmware
            self._fs_nominal = float(h.fs_nominal_hz or self._fs_nominal)
            self._adc_bits = int(h.adc_bits or 12)
            self._block_samples = int(h.block_samples or 0) or None
            self._cap = int(WINDOW_S * self._fs_nominal)
            if data_kind is not None:
                self._data_kind = data_kind
            self._last_frame = self._clock()

    def on_block(self, blk: RefBlock, host_utc_ns: int) -> None:
        with self._lock:
            now = self._clock()
            self._last_frame = now
            self._last_block = now
            self._blocks_received += 1
            if blk.flags & FLAG_OVERRUN:
                self._overruns += 1
            if blk.flags & 2:  # clipping suspected (protocol flag bit 1)
                self._clipped_blocks += 1
            reset = bool(blk.flags & FLAG_RESET)
            if reset:
                self._resets += 1
                self._gaps_in_window = True
                self._last_seq = blk.seq
            elif self._last_seq is not None and blk.seq > self._last_seq + 1:
                self._blocks_dropped += blk.seq - self._last_seq - 1
                self._gaps_in_window = True
                self._last_gap_at_sample = len(self._samples)
            elif self._last_seq is not None and blk.seq <= self._last_seq:
                logger.debug("ignoring non-increasing seq %s (last %s)", blk.seq, self._last_seq)
                return
            self._last_seq = blk.seq
            self._slope.append((int(blk.ticks_us_end), int(blk.sample_index + blk.n_samples)))

            samples = blk.samples()
            self._samples.extend(samples)
            overflow = len(self._samples) - self._cap
            if overflow > 0:
                for _ in range(overflow):
                    self._samples.popleft()

    def on_heartbeat(self, hb: Heartbeat) -> None:
        with self._lock:
            self._last_frame = self._clock()
            self._hb_uptime_ms = int(hb.uptime_ms)
            self._overruns = max(self._overruns, int(hb.overruns))

    def on_parser_stats(self, parser) -> None:
        with self._lock:
            self._crc_errors = int(getattr(parser, "crc_errors", 0))

    def set_data_kind(self, data_kind: DataKind) -> None:
        with self._lock:
            self._data_kind = data_kind

    # -- derived state --------------------------------------------------------
    def _fs_est(self) -> Optional[float]:
        if len(self._slope) < 3:
            return None
        ticks = np.array([t for t, _ in self._slope], dtype=np.float64)
        samples = np.array([s for _, s in self._slope], dtype=np.float64)
        if np.ptp(ticks) <= 0:
            return None
        try:
            slope = stats.theilslopes(samples, ticks).slope  # samples per microsecond
        except Exception:  # noqa: BLE001 - degenerate input must not crash the readout
            return None
        fs = float(slope) * 1e6
        return fs if np.isfinite(fs) and fs > 0 else None

    def is_connected(self) -> bool:
        with self._lock:
            if self._last_frame is None:
                return False
            return (self._clock() - self._last_frame).total_seconds() < STALE_AFTER_S

    def status(self) -> DeviceStatus:
        with self._lock:
            fs_est = self._fs_est()
            return DeviceStatus(
                device_id=self._device_id or "unknown",
                connected=self.is_connected(),
                data_kind=self._data_kind,
                last_seen_utc=self._last_frame,
                firmware_version=self._firmware,
                uptime_s=None if self._hb_uptime_ms is None else self._hb_uptime_ms / 1000.0,
                blocks_received=self._blocks_received,
                blocks_dropped=self._blocks_dropped,
                crc_errors=self._crc_errors,
                last_sequence=self._last_seq,
                fs_nominal_hz=self._fs_nominal,
                fs_est_hz=fs_est,
            )

    def _window(self) -> tuple[np.ndarray, int]:
        """The last contiguous run of samples (after the most recent gap)."""
        with self._lock:
            values = np.fromiter(self._samples, dtype=np.float64, count=len(self._samples))
            start = 0 if self._last_gap_at_sample is None else max(0, self._last_gap_at_sample)
        if start >= values.size:
            return np.empty(0, dtype=np.float64), 0
        return values[start:], int(start)

    def latest(self) -> ReferenceLatest:
        with self._lock:
            data_kind = self._data_kind
            fs = self._fs_est() or self._fs_nominal
            gap_flag = self._gaps_in_window
            last_block = self._last_block
        if not self.is_connected():
            return ReferenceLatest(session_id=None, timestamp_utc=None, frequency_hz=None,
                                   data_kind=data_kind, gap_flag=gap_flag,
                                   note="device is stale: no frame for more than 5 s")
        samples, _ = self._window()
        if samples.size < MIN_CONTIGUOUS_S * fs:
            return ReferenceLatest(session_id=None, timestamp_utc=self._clock(), frequency_hz=None,
                                   data_kind=data_kind, gap_flag=gap_flag,
                                   note="fewer than 5 s of contiguous samples")
        peak_to_peak = float(np.ptp(samples))
        if peak_to_peak < ReferenceConfig().min_peak_to_peak_counts:
            return ReferenceLatest(session_id=None, timestamp_utc=self._clock(), frequency_hz=None,
                                   data_kind=data_kind, gap_flag=gap_flag,
                                   note="amplitude below the trust threshold (no AC signal?)")
        centred = samples - float(np.mean(samples))
        try:
            half = float(ReferenceConfig().condition_half_width_hz)
            sos = signal.butter(4, [(self._nominal_hz - half) / (fs / 2.0),
                                    (self._nominal_hz + half) / (fs / 2.0)],
                                btype="bandpass", output="sos")
            conditioned = signal.sosfiltfilt(sos, centred)
        except Exception:  # noqa: BLE001 - fall back to the raw waveform
            logger.debug("band-pass conditioning failed for the live readout", exc_info=True)
            conditioned = centred
        crossings, cycles = zero_crossing_frequency(conditioned, fs, nominal_hz=self._nominal_hz)
        if cycles.size == 0:
            return ReferenceLatest(session_id=None, timestamp_utc=self._clock(), frequency_hz=None,
                                   data_kind=data_kind, gap_flag=gap_flag,
                                   note="no usable zero crossings in the window")
        mid_t = 0.5 * (crossings[:-1] + crossings[1:])
        keep = mid_t >= (crossings[-1] - MEDIAN_WINDOW_S if crossings.size else 0.0)
        values = cycles[keep]
        values = values[np.isfinite(values)]
        if values.size < 5:
            return ReferenceLatest(session_id=None, timestamp_utc=self._clock(), frequency_hz=None,
                                   data_kind=data_kind, gap_flag=gap_flag,
                                   note="not enough clean cycles in the last 10 s")
        note = None
        if gap_flag:
            note = "a gap occurred in the window; only the contiguous tail was used"
        return ReferenceLatest(
            session_id=None,
            timestamp_utc=last_block or self._clock(),
            frequency_hz=float(np.median(values)),
            quality=None,
            gap_flag=gap_flag,
            data_kind=data_kind,
            note=note,
        )

    def health(self) -> tuple[bool, list[str]]:
        warnings: list[str] = []
        with self._lock:
            last_block_ago = None if self._last_block is None else (self._clock() - self._last_block).total_seconds()
            dropped = self._blocks_dropped
            crc = self._crc_errors
            clipped = self._clipped_blocks
            resets = self._resets
            fs_est = self._fs_est()
            samples, _ = self._window()
            fs_nominal = self._fs_nominal
            data_kind = self._data_kind
        if not self.is_connected():
            warnings.append("no frames for more than 5 s")
        if last_block_ago is not None and last_block_ago > 60:
            warnings.append("no acquisition block for more than 60 s")
        if dropped:
            warnings.append(f"{dropped} block(s) dropped (sequence gaps)")
        if crc:
            warnings.append(f"{crc} CRC error(s) discarded by the parser")
        if fs_est is not None and fs_nominal:
            ppm = (fs_est - fs_nominal) / fs_nominal * 1e6
            if abs(ppm) > FS_PPM_WARN:
                warnings.append(f"sample-rate estimate differs from nominal by {ppm:+.0f} ppm")
        if clipped:
            warnings.append(f"{clipped} block(s) flagged suspected clipping")
        if resets:
            warnings.append(f"{resets} device reset(s)")
        if samples.size and float(np.std(samples)) < ReferenceConfig().flatline_std_counts:
            warnings.append("signal looks flat (no AC component)")
        if data_kind == "synthetic":
            warnings.append("SIMULATED DEVICE — not a measurement")
        return (not warnings), warnings
