"""AcquisitionController — the object the API and the dashboard talk to (batch E3-Q).

Wires ``Receiver → FrameParser → (HELLO → start session, REF_BLOCK → ingestor + monitor,
HEARTBEAT → monitor, AUDIO_BLOCK → audio ingestor)``. Only **one** source is active at a
time. The simulator's session and status always carry ``data_kind="synthetic"`` and its
warnings always include "SIMULATED DEVICE — not a measurement".
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Callable, Optional

from app.acquisition.audio_capture import AudioCapture, AudioCaptureActive, AudioCaptureUnavailable
from app.acquisition.device_monitor import DeviceMonitor
from app.acquisition.protocol import (
    AudioBlock, Frame, Heartbeat, Hello, RefBlock, STREAM_AUDIO,
)
from app.acquisition.receivers import InMemorySource, Receiver, SerialSource, TcpSource
from app.acquisition.reference_ingest import ReferenceIngestor
from app.acquisition.session_manager import SessionManager
from app.acquisition.simulator import FaultPlan, SimulatedDevice
from app.schemas.platform import ReferenceLatest, ReferenceSessionInfo, ReferenceStatus

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.database.engine import Database

logger = logging.getLogger(__name__)

HELLO_TIMEOUT_S = 5.0


class DeviceTimeoutError(RuntimeError):
    """No HELLO frame arrived within the timeout (the API maps this to 504)."""


class NoActiveSessionError(RuntimeError):
    """Asked to stop when nothing is running (the API maps this to 409)."""


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AcquisitionController:
    """Owns the reference source, the session manager and the live monitor."""

    def __init__(self, db: Optional["Database"] = None, sessions: Optional[SessionManager] = None) -> None:
        self._sessions = sessions or SessionManager(db)
        self._monitor = DeviceMonitor()
        self._lock = threading.RLock()
        self._receiver: Optional[Receiver] = None
        self._sim_thread: Optional[threading.Thread] = None
        self._source_kind: Optional[str] = None
        self._data_kind: str = "measured"
        self._ingestor: Optional[ReferenceIngestor] = None
        self._capture: Optional[AudioCapture] = None
        self._hello_event = threading.Event()
        self._hello: Optional[Hello] = None
        self._warnings: list[str] = []
        self._stopping = False

    # -- frame handling -------------------------------------------------------
    def _handle_frame(self, frame: Frame, host_utc_ns: int, host_monotonic_ns: int) -> None:
        if isinstance(frame, Hello):
            self._on_hello(frame)
            return
        if isinstance(frame, RefBlock):
            with self._lock:
                ingestor = self._ingestor
            if ingestor is not None and not ingestor.closed:
                try:
                    ingestor.handle_block(frame, host_utc_ns=host_utc_ns,
                                          host_monotonic_ns=host_monotonic_ns)
                except Exception:  # noqa: BLE001 - one bad block must not stop the session
                    logger.exception("ingestor rejected a block")
            self._monitor.on_block(frame, host_utc_ns)
            return
        if isinstance(frame, Heartbeat):
            self._monitor.on_heartbeat(frame)
            return
        if isinstance(frame, AudioBlock):
            with self._lock:
                capture = self._capture
            if capture is None:
                logger.debug("audio block seq=%s with no capture running", frame.seq)
                return
            capture.add(frame)
            return
        logger.debug("ignoring frame %r", frame)

    def _on_hello(self, hello: Hello) -> None:
        with self._lock:
            self._hello = hello
            self._monitor.on_hello(hello, self._data_kind)
            if self._ingestor is not None and not self._ingestor.closed:
                self._hello_event.set()
                return
            try:
                _, ingestor = self._sessions.start_session(
                    source=self._source_kind or "serial",
                    device_id=hello.device_id,
                    firmware_version=hello.firmware,
                    fs_nominal_hz=float(hello.fs_nominal_hz or 2000),
                    block_samples=int(hello.block_samples or 1000),
                    data_kind=self._data_kind,
                )
            except Exception as exc:  # noqa: BLE001 - surface as a warning, keep the stream alive
                logger.exception("could not start a session from HELLO")
                self._warnings.append(f"session could not start: {type(exc).__name__}: {exc}")
                return
            self._ingestor = ingestor
            self._hello_event.set()

    # -- lifecycle ------------------------------------------------------------
    def _reset_state(self, *, source_kind: str, data_kind: str) -> None:
        with self._lock:
            self._receiver = None
            self._sim_thread = None
            self._ingestor = None
            self._hello = None
            self._hello_event = threading.Event()
            self._source_kind = source_kind
            self._data_kind = data_kind
            self._warnings = []
            self._stopping = False
            self._monitor = DeviceMonitor(data_kind=data_kind)
        if data_kind == "synthetic":
            self._monitor.set_data_kind("synthetic")

    def start_simulator(
        self,
        *,
        duration_s: float = 600.0,
        speedup: float = 1.0,
        faults: Optional[FaultPlan] = None,
        seed: int = 0,
        fs_hz: float = 2000.0,
        block_samples: int = 1000,
        on_complete: Optional[Callable[[], None]] = None,
    ) -> ReferenceSessionInfo:
        """Run the synthetic device through the real protocol and return the open session."""
        with self._lock:
            if self._sessions.active() is not None:
                raise RuntimeError("a reference session is already active")
        self._reset_state(source_kind="simulator", data_kind="synthetic")
        device = SimulatedDevice(duration_s=duration_s, fs_hz=fs_hz, block_samples=block_samples,
                                 seed=seed, faults=faults)
        self._hello = None
        info, ingestor = self._sessions.start_session(
            source="simulator",
            device_id=device.device_id,
            firmware_version=device.firmware,
            fs_nominal_hz=device.fs_hz,
            block_samples=device.block_samples,
            data_kind="synthetic",
            measurement_interface="SYNTHETIC-SIMULATOR",
            calibration_id="SIM-NONE",
            clock_sync_source="simulated",
            clock_uncertainty_ms=50.0,
            notes="Simulated ESP32 (SAMAY-SIM) — synthetic data, not a measurement.",
        )
        with self._lock:
            self._ingestor = ingestor
            self._monitor.on_hello(
                Hello(device.device_id, device.firmware, int(device.fs_hz), 12,
                      device.block_samples, 1), "synthetic",
            )

        def _run() -> None:
            source = InMemorySource(device.realtime(speedup))
            receiver = Receiver(lambda: source, on_frame=self._handle_frame,
                                connection_name="simulator", reconnect=False)
            with self._lock:
                self._receiver = receiver
            receiver.start()
            receiver.join()
            self._monitor.on_parser_stats(receiver.parser)
            try:
                self.stop()
            except Exception:  # noqa: BLE001 - already stopped
                logger.debug("simulator session already stopped", exc_info=True)
            if on_complete is not None:
                try:
                    on_complete()
                except Exception:  # noqa: BLE001
                    logger.exception("simulator completion hook failed")

        self._sim_thread = threading.Thread(target=_run, daemon=True, name="samay-simulator")
        self._sim_thread.start()
        return info

    def _start_hardware(self, factory: Callable[[], object], *, name: str, kind: str) -> ReferenceSessionInfo:
        with self._lock:
            if self._sessions.active() is not None:
                raise RuntimeError("a reference session is already active")
        self._reset_state(source_kind=kind, data_kind="measured")
        receiver = Receiver(factory, on_frame=self._handle_frame, connection_name=name)
        with self._lock:
            self._receiver = receiver
        receiver.start()
        if not self._hello_event.wait(HELLO_TIMEOUT_S):
            self.stop(force=True)
            raise DeviceTimeoutError(f"no HELLO frame from {name} within {HELLO_TIMEOUT_S:g} s")
        active = self._sessions.active()
        if active is None:  # pragma: no cover - HELLO arrived but the session failed
            raise DeviceTimeoutError("HELLO received but the session could not start")
        return active

    def start_serial(self, port: str, baud: int = 921600) -> ReferenceSessionInfo:
        return self._start_hardware(lambda: SerialSource(port, baud), name=f"serial:{port}", kind="serial")

    def start_tcp(self, host: str, port: int) -> ReferenceSessionInfo:
        return self._start_hardware(lambda: TcpSource(host, port), name=f"tcp:{host}:{port}", kind="tcp")

    def stop(self, *, force: bool = False) -> Optional[ReferenceSessionInfo]:
        """Stop whatever is active (idempotent). Returns the closed session or ``None``."""
        with self._lock:
            if self._stopping:
                return None
            self._stopping = True
            receiver, sim_thread = self._receiver, self._sim_thread
            capture, self._capture = self._capture, None
        if capture is not None:
            # No stream means no more audio: close the take rather than leave it open.
            try:
                capture.finish()
            except Exception:  # noqa: BLE001 - stopping must never raise
                logger.debug("closing the audio capture failed", exc_info=True)
        if receiver is not None:
            receiver.stop()
        if sim_thread is not None and sim_thread is not threading.current_thread():
            sim_thread.join(timeout=10.0)
        try:
            return self._sessions.stop_session(reason="operator" if not force else "shutdown")
        except RuntimeError:
            return None
        finally:
            with self._lock:
                self._ingestor = None
                self._stopping = False

    # -- live audio capture ---------------------------------------------------
    def start_audio_capture(self) -> None:
        """Begin collecting the device's AUDIO_BLOCK stream (needs a live session)."""
        with self._lock:
            if self._sessions.active() is None:
                raise AudioCaptureUnavailable(
                    "no reference session is running; start one to receive audio"
                )
            if self._capture is not None and self._capture.active:
                raise AudioCaptureActive("audio capture is already running")
            self._capture = AudioCapture()

    def stop_audio_capture(self) -> Optional[dict]:
        """Close the capture and return the take, or ``None`` if nothing ran."""
        with self._lock:
            capture, self._capture = self._capture, None
        if capture is None:
            return None
        return capture.finish()

    def shutdown(self) -> None:
        """Stop receiver threads and close any open session (application shutdown)."""
        if self._receiver is not None:
            self._receiver.stop()
        try:
            self.stop(force=True)
        except Exception:  # noqa: BLE001
            logger.debug("shutdown while stopping", exc_info=True)

    # -- read models ----------------------------------------------------------
    def status(self) -> ReferenceStatus:
        healthy, warnings = self._monitor.health()
        active = self._sessions.active()
        with self._lock:
            extra = list(self._warnings)
            data_kind = self._data_kind
        all_warnings = warnings + extra
        if data_kind == "synthetic" and not any("SIMULATED" in w for w in all_warnings):
            all_warnings.append("SIMULATED DEVICE — not a measurement")
        return ReferenceStatus(device=self._monitor.status(), active_session=active,
                               healthy=healthy, warnings=all_warnings, data_kind=data_kind)

    def latest(self) -> ReferenceLatest:
        latest = self._monitor.latest()
        active = self._sessions.active()
        if active is not None:
            latest = latest.model_copy(update={"session_id": active.session_id})
        return latest

    def list_sessions(self) -> list[ReferenceSessionInfo]:
        return self._sessions.list_sessions()


_CONTROLLER: Optional[AcquisitionController] = None
_CONTROLLER_LOCK = threading.Lock()


def get_controller() -> AcquisitionController:
    """Process-wide controller (the API dependency uses this)."""
    global _CONTROLLER
    with _CONTROLLER_LOCK:
        if _CONTROLLER is None:
            _CONTROLLER = AcquisitionController()
        return _CONTROLLER


def reset_controller() -> None:
    """Drop the singleton without stopping hardware (tests call ``shutdown`` first)."""
    global _CONTROLLER
    with _CONTROLLER_LOCK:
        _CONTROLLER = None
