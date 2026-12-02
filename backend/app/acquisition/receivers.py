"""Transports: USB serial / TCP / in-memory, feeding the v1 frame parser (batch E3-Q).

``Receiver`` is a thread whose only job is ``read → parse → dispatch``. It never
dies on a callback exception (logged and counted), keeps parser statistics, and
reconnects with a capped backoff. Tests use an in-memory ``StreamSource`` fed by
``SimulatedDevice.byte_stream()`` — no hardware, no sockets (except one loopback
TCP test).
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Iterator, Optional, Protocol

from app.acquisition.protocol import Frame, FrameParser

logger = logging.getLogger(__name__)

READ_SIZE = 4096
MAX_BACKOFF_S = 5.0


class StreamSource(Protocol):
    """Anything that can hand back raw bytes (serial port, socket, test fake)."""

    def read(self, n: int) -> bytes: ...

    def close(self) -> None: ...


class InMemorySource:
    """A ``StreamSource`` over an iterator of byte chunks (tests, the simulator)."""

    def __init__(self, chunks: Iterator[bytes]) -> None:
        self._chunks = iter(chunks)
        self._buffer = bytearray()
        self._eof = False
        self._closed = False

    def read(self, n: int) -> bytes:
        while len(self._buffer) < n and not self._eof:
            try:
                self._buffer.extend(next(self._chunks))
            except StopIteration:
                self._eof = True
        out = bytes(self._buffer[:n])
        del self._buffer[:n]
        return out

    def close(self) -> None:
        self._closed = True
        self._eof = True

    @property
    def eof(self) -> bool:
        return self._eof and not self._buffer


class SerialSource:
    """pyserial wrapper. Imported lazily so the package works without pyserial."""

    def __init__(self, port: str, baud: int = 921600, timeout: float = 0.2) -> None:
        try:
            import serial  # noqa: PLC0415 - optional dependency
        except ImportError as exc:  # pragma: no cover - depends on the environment
            raise RuntimeError(
                "pyserial is not installed; install backend/requirements.txt to use USB serial"
            ) from exc
        self.port = port
        self.baud = int(baud)
        self._serial = serial.Serial(port=port, baudrate=self.baud, timeout=timeout)

    def read(self, n: int) -> bytes:
        try:
            return self._serial.read(n)
        except Exception as exc:  # noqa: BLE001 - a broken port must surface to the receiver
            raise ConnectionError(f"serial read failed on {self.port}: {type(exc).__name__}") from exc

    def close(self) -> None:
        try:
            self._serial.close()
        except Exception:  # noqa: BLE001
            logger.debug("closing %s failed", self.port, exc_info=True)


class TcpSource:
    """Plain TCP socket; the bytes are identical to the serial stream."""

    def __init__(self, host: str, port: int, timeout: float = 0.5) -> None:
        import socket  # noqa: PLC0415 - stdlib, imported where used

        self.host, self.port = host, int(port)
        self._socket = socket.create_connection((self.host, self.port), timeout=timeout)
        self._socket.settimeout(timeout)

    def read(self, n: int) -> bytes:
        try:
            return self._socket.recv(n)
        except TimeoutError:
            return b""
        except OSError as exc:
            raise ConnectionError(f"tcp read failed on {self.host}:{self.port}") from exc

    def close(self) -> None:
        try:
            self._socket.close()
        except OSError:  # pragma: no cover
            logger.debug("closing tcp socket failed", exc_info=True)


class Receiver(threading.Thread):
    """Reads a ``StreamSource``, parses frames and dispatches them (never crashes silently)."""

    def __init__(
        self,
        source_factory: Callable[[], StreamSource],
        *,
        on_frame: Callable[[Frame, int, int], None],
        connection_name: str = "source",
        sleep: Callable[[float], None] = time.sleep,
        clock_ns: Optional[Callable[[], int]] = None,
        reconnect: bool = True,
        max_backoff_s: float = MAX_BACKOFF_S,
    ) -> None:
        super().__init__(daemon=True, name=f"samay-receiver-{connection_name}")
        self._source_factory = source_factory
        self._on_frame = on_frame
        self.connection_name = connection_name
        self._sleep = sleep
        self._sync_to_wall_clock = clock_ns is None
        self._clock_ns = clock_ns or (lambda: time.time_ns())
        self._reconnect = reconnect
        self._max_backoff = float(max_backoff_s)
        self._stop_event = threading.Event()
        self._parser = FrameParser()
        self.callback_errors = 0
        self.connect_attempts = 0
        self.reconnects = 0
        self.last_error: Optional[str] = None

    @property
    def parser(self) -> FrameParser:
        return self._parser

    def stop(self) -> None:
        self._stop_event.set()
        source = getattr(self, "_source", None)
        if source is not None:
            try:
                source.close()
            except Exception:  # noqa: BLE001
                logger.debug("closing source failed", exc_info=True)

    def _dispatch(self, frames: list[Frame]) -> None:
        for frame in frames:
            host_utc_ns = self._clock_ns()
            try:
                self._on_frame(frame, host_utc_ns, time.monotonic_ns())
            except Exception:  # noqa: BLE001 - a callback bug must not kill the thread
                self.callback_errors += 1
                logger.exception("frame callback failed (%s)", self.connection_name)

    def run(self) -> None:  # noqa: D102 - Thread API
        backoff = 0.1
        while not self._stop_event.is_set():
            try:
                self.connect_attempts += 1
                self._source = self._source_factory()
            except Exception as exc:  # noqa: BLE001 - connection refused, port busy, ...
                self.last_error = f"{type(exc).__name__}: {exc}"
                logger.warning("could not open %s: %s", self.connection_name, self.last_error)
                if not self._reconnect:
                    return
                self._sleep(backoff)
                backoff = min(self._max_backoff, backoff * 2)
                continue
            backoff = 0.1
            try:
                while not self._stop_event.is_set():
                    data = self._source.read(READ_SIZE)
                    if not data:
                        if getattr(self._source, "eof", False):
                            return  # a finite source (simulator/tests) finished
                        continue
                    self._dispatch(self._parser.feed(data))
            except Exception as exc:  # noqa: BLE001
                self.last_error = f"{type(exc).__name__}: {exc}"
                logger.warning("connection %s failed: %s", self.connection_name, self.last_error)
            finally:
                try:
                    self._source.close()
                except Exception:  # noqa: BLE001
                    logger.debug("closing source failed", exc_info=True)
            if self._stop_event.is_set() or not self._reconnect:
                return
            self.reconnects += 1
            self._sleep(backoff)
            backoff = min(self._max_backoff, backoff * 2)
