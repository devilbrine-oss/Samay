"""Tests for app.acquisition.receivers (transports + the receiver thread)."""
from __future__ import annotations

import socket
import threading
import time

import pytest

from app.acquisition import protocol as p
from app.acquisition.receivers import InMemorySource, Receiver, TcpSource
from app.acquisition.simulator import SimulatedDevice


def _collect(chunks, *, timeout=10.0):
    frames: list = []
    lock = threading.Lock()

    def on_frame(frame, host_utc_ns, host_monotonic_ns):
        with lock:
            frames.append(frame)

    source = InMemorySource(iter(chunks))
    receiver = Receiver(lambda: source, on_frame=on_frame, connection_name="test", reconnect=False)
    receiver.start()
    receiver.join(timeout)
    assert not receiver.is_alive()
    return frames, receiver


def test_in_memory_source_delivers_every_frame():
    sim = SimulatedDevice(duration_s=4.0, seed=51)
    frames, receiver = _collect(sim.byte_stream())
    blocks = [f for f in frames if isinstance(f, p.RefBlock)]
    assert len(blocks) == sim.n_total // sim.block_samples
    assert receiver.parser.crc_errors == 0


def test_a_callback_exception_does_not_kill_the_thread():
    calls = {"n": 0}

    def on_frame(frame, host_utc_ns, host_monotonic_ns):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("callback bug")

    sim = SimulatedDevice(duration_s=2.0, seed=52)
    source = InMemorySource(sim.byte_stream())
    receiver = Receiver(lambda: source, on_frame=on_frame, connection_name="boom", reconnect=False)
    receiver.start()
    receiver.join(10.0)
    assert not receiver.is_alive()
    assert receiver.callback_errors == 1
    assert calls["n"] > 1


def test_receiver_reconnects_after_a_source_error():
    attempts = {"n": 0}
    frames: list = []
    status = {"connected": False}

    class FlakySource(InMemorySource):
        def read(self, n: int) -> bytes:
            if not status["connected"]:
                status["connected"] = True
                raise ConnectionError("cable pulled")
            return super().read(n)

    def factory():
        attempts["n"] += 1
        return FlakySource(SimulatedDevice(duration_s=1.0, seed=53).byte_stream())

    receiver = Receiver(factory, on_frame=lambda *a: frames.append(a[0]), connection_name="flaky",
                        sleep=lambda s: None)
    receiver.start()
    receiver.join(15.0)
    assert attempts["n"] >= 2
    assert receiver.reconnects >= 1


def test_loopback_tcp_end_to_end():
    sim = SimulatedDevice(duration_s=3.0, seed=54)
    payload = b"".join(sim.byte_stream())

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]

    def serve():
        conn, _ = server.accept()
        try:
            conn.sendall(payload)
        finally:
            conn.close()
            server.close()

    threading.Thread(target=serve, daemon=True).start()

    frames: list = []
    receiver = Receiver(lambda: TcpSource("127.0.0.1", port),
                        on_frame=lambda f, u, m: frames.append(f), connection_name="tcp",
                        reconnect=False)
    receiver.start()
    receiver.join(20.0)
    blocks = [f for f in frames if isinstance(f, p.RefBlock)]
    assert len(blocks) == sim.n_total // sim.block_samples


def test_receiver_stop_is_prompt():
    sim = SimulatedDevice(duration_s=600.0, seed=55)
    source = InMemorySource(sim.realtime(speedup=1.0))
    receiver = Receiver(lambda: source, on_frame=lambda *a: None, connection_name="slow")
    receiver.start()
    time.sleep(0.05)
    receiver.stop()
    receiver.join(5.0)
    assert not receiver.is_alive()


def test_serial_source_reports_a_clear_error_without_pyserial(monkeypatch):
    import app.acquisition.receivers as receivers

    real_import = __builtins__["__import__"] if isinstance(__builtins__, dict) else __import__

    def fake_import(name, *args, **kwargs):
        if name == "serial":
            raise ImportError("no pyserial")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr("builtins.__import__", fake_import)
    with pytest.raises(RuntimeError, match="pyserial"):
        receivers.SerialSource("COM1")
