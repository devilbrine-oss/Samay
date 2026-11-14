"""Tests for app.acquisition.device_monitor (status, health, latest frequency)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from app.acquisition import protocol as p
from app.acquisition.device_monitor import DeviceMonitor
from app.acquisition.simulator import SimulatedDevice

T0 = datetime(2026, 11, 10, 10, 0, tzinfo=timezone.utc)


class FakeClock:
    def __init__(self, start: datetime = T0) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


def _feed(monitor: DeviceMonitor, sim: SimulatedDevice, *, limit: int | None = None) -> None:
    parser = p.FrameParser()
    count = 0
    for chunk in sim.byte_stream():
        for frame in parser.feed(chunk):
            if isinstance(frame, p.Hello):
                monitor.on_hello(frame, "synthetic")
            elif isinstance(frame, p.RefBlock):
                monitor.on_block(frame, host_utc_ns=0)
                count += 1
                if limit is not None and count >= limit:
                    monitor.on_parser_stats(parser)
                    return
            elif isinstance(frame, p.Heartbeat):
                monitor.on_heartbeat(frame)
    monitor.on_parser_stats(parser)


def test_stale_device_is_disconnected_and_reports_no_frequency():
    clock = FakeClock()
    monitor = DeviceMonitor(clock=clock, fs_nominal_hz=2000.0, data_kind="synthetic")
    _feed(monitor, SimulatedDevice(duration_s=12.0, seed=41))
    assert monitor.status().connected is True
    first = monitor.latest()
    assert first.frequency_hz is not None
    assert 45.0 < first.frequency_hz < 55.0
    assert first.data_kind == "synthetic"

    clock.advance(6.0)
    status = monitor.status()
    assert status.connected is False
    stale = monitor.latest()
    assert stale.frequency_hz is None
    assert "stale" in (stale.note or "")
    assert any("no frames" in w for w in monitor.health()[1])


def test_frequency_readout_tracks_a_simulated_plus_100_ppm_device():
    clock = FakeClock()
    monitor = DeviceMonitor(clock=clock, fs_nominal_hz=2000.0, data_kind="synthetic")
    _feed(monitor, SimulatedDevice(duration_s=12.0, seed=42, fs_error_ppm=100.0))
    status = monitor.status()
    assert status.fs_est_hz is not None
    assert abs(status.fs_est_hz - 2000.0 * 1.0001) / 2000.0 * 1e6 < 20.0


def test_sequence_gaps_are_counted():
    clock = FakeClock()
    monitor = DeviceMonitor(clock=clock, fs_nominal_hz=2000.0, data_kind="synthetic")
    from app.acquisition.simulator import FaultPlan

    _feed(monitor, SimulatedDevice(duration_s=12.0, seed=43, faults=FaultPlan(drop_blocks={2, 3})))
    assert monitor.status().blocks_dropped == 2
    assert monitor.latest().gap_flag is True


def test_synthetic_kind_propagates_and_is_warned_about():
    clock = FakeClock()
    monitor = DeviceMonitor(clock=clock, fs_nominal_hz=2000.0, data_kind="synthetic")
    _feed(monitor, SimulatedDevice(duration_s=6.0, seed=44))
    assert monitor.status().data_kind == "synthetic"
    healthy, warnings = monitor.health()
    assert any("SIMULATED" in w for w in warnings)


def test_too_little_data_yields_no_number():
    clock = FakeClock()
    monitor = DeviceMonitor(clock=clock, fs_nominal_hz=2000.0)
    monitor.on_hello(p.Hello("DEV", "fw", 2000, 12, 1000, 1))
    monitor.on_block(p.RefBlock(0, 0, 1000, 0, 0, 499, bytes(2000)), host_utc_ns=0)
    latest = monitor.latest()
    assert latest.frequency_hz is None
    assert "contiguous" in (latest.note or "")


def test_flat_signal_is_not_reported_as_a_frequency():
    clock = FakeClock()
    monitor = DeviceMonitor(clock=clock, fs_nominal_hz=2000.0)
    monitor.on_hello(p.Hello("DEV", "fw", 2000, 12, 20000, 1))
    flat = np.full(20000, 2048, dtype="<u2").tobytes()
    monitor.on_block(p.RefBlock(0, 0, 20000, 0, 0, 1000, flat), host_utc_ns=0)
    assert monitor.latest().frequency_hz is None
