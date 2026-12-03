"""Reference routes (batch E5-Q): status, sessions, upload/process, simulator, serial, TCP."""
from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import shutil
import uuid
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, UploadFile
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.api.deps import get_acquisition, require_token
from app.api.errors import ApiError
from app.core.ids import is_valid_session_id, new_session_id
from app.core.paths import reference_dir
from app.schemas.platform import ReferenceLatest, ReferenceSessionInfo, ReferenceStatus

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/reference", tags=["reference"])

_MAX_MANIFEST = 20 * 1024 * 1024
_MAX_SAMPLES = 500 * 1024 * 1024
_CHUNK = 1024 * 1024


class SimulatorStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    duration_s: float = Field(120.0, ge=10, le=3600)
    speedup: float = Field(20.0, ge=1, le=1000)
    seed: int = 0
    faults: Optional[dict[str, Any]] = None


class SerialStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    port: str
    baud: int = Field(921600, ge=1200, le=4000000)


class TcpStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    host: str
    port: int = Field(..., ge=1, le=65535)


def _build_faults(raw: Optional[dict[str, Any]]):
    from app.acquisition.simulator import FaultPlan

    if not raw:
        return FaultPlan()
    allowed_sets = {"drop_blocks", "duplicate_blocks", "corrupt_blocks", "swap_with_next",
                    "overrun_blocks"}
    allowed_scalars = {"reset_at_block", "garbage_between_frames"}
    unknown = set(raw) - allowed_sets - allowed_scalars
    if unknown:
        raise ApiError(422, "INVALID_REQUEST", f"unknown fault(s): {sorted(unknown)}")
    try:
        kwargs: dict[str, Any] = {
            key: {int(v) for v in value} for key, value in raw.items() if key in allowed_sets
        }
        if raw.get("reset_at_block") is not None:
            kwargs["reset_at_block"] = int(raw["reset_at_block"])
        if raw.get("garbage_between_frames"):
            kwargs["garbage_between_frames"] = max(0, int(raw["garbage_between_frames"]))
        return FaultPlan(**kwargs)
    except (TypeError, ValueError) as exc:
        raise ApiError(422, "INVALID_REQUEST", "fault plan could not be parsed") from exc


@router.get("/status", response_model=ReferenceStatus)
def reference_status(controller=Depends(get_acquisition)) -> ReferenceStatus:
    return controller.status()


@router.get("/latest", response_model=ReferenceLatest)
def reference_latest(controller=Depends(get_acquisition)) -> ReferenceLatest:
    return controller.latest()


@router.get("/sessions", response_model=list[ReferenceSessionInfo])
def reference_sessions(controller=Depends(get_acquisition)) -> list[ReferenceSessionInfo]:
    return controller.list_sessions()


def _copy_capped(source, dest: Path, cap: int) -> int:
    size = 0
    with dest.open("wb") as out:
        while True:
            block = source.read(_CHUNK)
            if not block:
                return size
            size += len(block)
            if size > cap:
                raise ApiError(413, "FILE_TOO_LARGE", f"upload exceeds {cap // (1024 * 1024)} MB")
            out.write(block)


def _manifest_metadata(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ApiError(422, "INVALID_REQUEST", "manifest.json is not valid JSON") from exc
    if not isinstance(data, dict):
        raise ApiError(422, "INVALID_REQUEST", "manifest.json must be an object")
    return data


def _relative(path: Path) -> str:
    from app.core.paths import get_data_root

    try:
        return path.resolve().relative_to(get_data_root().resolve()).as_posix()
    except ValueError as exc:  # pragma: no cover - defensive
        raise ApiError(400, "PATH_NOT_ALLOWED", "reference path escapes the data root") from exc


def _session_from_dir(directory: Path, session_id: str, meta: dict[str, Any]) -> ReferenceSessionInfo:
    blocks = directory / "blocks.jsonl"
    samples = directory / "samples.bin"
    n_blocks = 0
    if blocks.is_file():
        with blocks.open("rb") as fh:
            n_blocks = sum(1 for line in fh if line.strip())
    n_samples = samples.stat().st_size // 2 if samples.is_file() else 0
    start = meta.get("start_utc") or meta.get("t0_utc")
    start_utc = None
    if isinstance(start, str):
        try:
            start_utc = datetime.fromisoformat(start.replace("Z", "+00:00"))
        except ValueError:
            start_utc = None
    return ReferenceSessionInfo(
        session_id=session_id,
        device_id=meta.get("device_id"),
        source_kind="measured_raw",
        data_kind=str(meta.get("data_kind", "measured")),
        start_utc=start_utc,
        n_blocks=n_blocks,
        n_samples=n_samples,
        fs_nominal_hz=meta.get("fs_nominal_hz") or meta.get("fs_hz"),
        clock_sync_source=meta.get("clock_sync_source"),
        clock_uncertainty_ms=meta.get("clock_uncertainty_ms"),
        path=_relative(directory),
        created_utc=datetime.now(timezone.utc),
    )


def _register(info: ReferenceSessionInfo) -> None:
    from app.api.deps import get_db

    try:
        from app.database import repositories as repo

        with get_db().session() as session:
            repo.upsert_reference_session(session, info)
    except Exception:  # noqa: BLE001 - the files are on disk; the DB will re-register them
        logger.warning("could not register reference session %s", info.session_id, exc_info=True)


@router.post("/upload", response_model=ReferenceSessionInfo, status_code=201,
             dependencies=[Depends(require_token)])
def upload_reference(
    manifest: Optional[UploadFile] = File(None),
    blocks: Optional[UploadFile] = File(None),
    samples: Optional[UploadFile] = File(None),
    trace_csv: Optional[UploadFile] = File(None),
) -> ReferenceSessionInfo:
    root = reference_dir()
    root.mkdir(parents=True, exist_ok=True)
    if trace_csv is not None:
        session_id = new_session_id()
        target = root / f"{session_id}.csv"
        if target.exists():  # pragma: no cover - new ids do not collide twice
            raise ApiError(409, "SESSION_EXISTS", "that reference session already exists")
        try:
            _copy_capped(trace_csv.file, target, _MAX_MANIFEST)
        finally:
            trace_csv.file.close()
        info = ReferenceSessionInfo(session_id=session_id, source_kind="prerecorded_trace",
                                    data_kind="measured", path=_relative(target), n_blocks=1,
                                    created_utc=datetime.now(timezone.utc))
        _register(info)
        return info

    if manifest is None or blocks is None or samples is None:
        raise ApiError(422, "INVALID_REQUEST",
                       "send manifest + blocks + samples, or a single trace_csv")
    staging = root / f".upload-{new_session_id()}"
    staging.mkdir(parents=True, exist_ok=False)
    try:
        try:
            _copy_capped(manifest.file, staging / "manifest.json", _MAX_MANIFEST)
            _copy_capped(blocks.file, staging / "blocks.jsonl", _MAX_MANIFEST)
            _copy_capped(samples.file, staging / "samples.bin", _MAX_SAMPLES)
        finally:
            for handle in (manifest, blocks, samples):
                handle.file.close()

        meta = _manifest_metadata(staging / "manifest.json")
        declared = meta.get("session_id")
        session_id = declared if isinstance(declared, str) and is_valid_session_id(declared) \
            and "/" not in declared and "\\" not in declared else new_session_id()
        target = root / session_id
        if target.exists():
            raise ApiError(409, "SESSION_EXISTS", "that reference session already exists")
        staging.rename(target)

        try:  # structural validation through the loader (never trust the manifest alone)
            from app.dsp.reference_loader import load_reference_session

            session = load_reference_session(target)
            if getattr(session, "load_warnings", None):
                logger.info("reference %s loaded with %d warning(s)", session_id,
                            len(session.load_warnings))
        except ImportError:  # pragma: no cover - audio stack unavailable (CI without pandas)
            logger.warning("reference loader unavailable; structural checks only", exc_info=True)
        except Exception as exc:  # noqa: BLE001 - anything else means the session is unusable
            shutil.rmtree(target, ignore_errors=True)
            raise ApiError(422, "INVALID_REQUEST", "the reference session could not be loaded") from exc

        info = _session_from_dir(target, session_id, meta)
        _register(info)
        return info
    finally:
        shutil.rmtree(staging, ignore_errors=True)


@router.post("/sessions/{session_id}/process", response_model=dict,
             dependencies=[Depends(require_token)])
def process_reference_session(session_id: str, controller=Depends(get_acquisition)) -> dict:
    from app.physics.config import ReferenceConfig
    from app.services import science_services as ss

    if not is_valid_session_id(session_id) or "/" in session_id or "\\" in session_id:
        raise ApiError(400, "INVALID_REQUEST", "invalid session id")
    directory = reference_dir() / session_id
    if not directory.is_dir():
        csv = reference_dir() / f"{session_id}.csv"
        if not csv.is_file():
            raise ApiError(404, "REFERENCE_MISSING", f"unknown reference session {session_id}")
        directory = csv
    try:
        reference = ss.process_reference(directory, ReferenceConfig(), session_id=session_id)
        ss._write_reference_cache(session_id, reference)  # same writer the trace route reads
    except Exception as exc:  # noqa: BLE001 - the engine reports, the API maps
        logger.exception("reference processing failed for %s", session_id)
        raise ApiError(422, "REFERENCE_UNUSABLE", "the reference session could not be processed") from exc
    return {"session_id": session_id, "processed": True,
            "n_points": len(reference.trace.t_s), "data_kind": reference.data_kind}


@router.post("/simulator/start", response_model=ReferenceSessionInfo,
             dependencies=[Depends(require_token)])
def start_simulator(body: SimulatorStart, controller=Depends(get_acquisition)) -> ReferenceSessionInfo:
    faults = _build_faults(body.faults)
    try:
        return controller.start_simulator(duration_s=body.duration_s, speedup=body.speedup,
                                          faults=faults, seed=body.seed)
    except RuntimeError as exc:
        raise ApiError(409, "SESSION_ACTIVE", "a reference session is already active") from exc


@router.post("/simulator/stop", response_model=ReferenceSessionInfo,
             dependencies=[Depends(require_token)])
def stop_simulator(controller=Depends(get_acquisition)) -> ReferenceSessionInfo:
    closed = controller.stop()
    if closed is None:
        raise ApiError(409, "NO_ACTIVE_SESSION", "no reference session is active")
    return closed


@router.post("/serial/ports", dependencies=[Depends(require_token)])
def serial_ports() -> list[dict]:
    try:
        from serial.tools import list_ports
    except Exception:  # noqa: BLE001 - pyserial missing: no ports, never a 500
        logger.info("pyserial is unavailable; no serial ports listed")
        return []
    return [{"device": port.device, "description": port.description or ""} for port in list_ports.comports()]


@router.post("/serial/start", response_model=ReferenceSessionInfo,
             dependencies=[Depends(require_token)])
def start_serial(body: SerialStart,
                 controller=Depends(get_acquisition)) -> ReferenceSessionInfo:
    allowed = {entry["device"] for entry in serial_ports()}
    if body.port not in allowed:
        raise ApiError(422, "INVALID_REQUEST", "port is not one of the listed serial ports")
    from app.acquisition.controller import DeviceTimeoutError

    try:
        return controller.start_serial(body.port, body.baud)
    except DeviceTimeoutError as exc:
        raise ApiError(504, "DEVICE_TIMEOUT", "no HELLO frame arrived from the device") from exc
    except RuntimeError as exc:
        raise ApiError(409, "SESSION_ACTIVE", "a reference session is already active") from exc


def _private_host(host: str) -> bool:
    if host in ("localhost", "127.0.0.1", "::1"):
        return True
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_loopback or address.is_private


@router.post("/tcp/start", response_model=ReferenceSessionInfo,
             dependencies=[Depends(require_token)])
def start_tcp(body: TcpStart, controller=Depends(get_acquisition)) -> ReferenceSessionInfo:
    if not _private_host(body.host):
        raise ApiError(422, "INVALID_REQUEST", "host must be loopback or a private address")
    from app.acquisition.controller import DeviceTimeoutError

    try:
        return controller.start_tcp(body.host, body.port)
    except DeviceTimeoutError as exc:
        raise ApiError(504, "DEVICE_TIMEOUT", "no HELLO frame arrived from the device") from exc
    except RuntimeError as exc:
        raise ApiError(409, "SESSION_ACTIVE", "a reference session is already active") from exc


@router.post("/stop", response_model=Optional[ReferenceSessionInfo],
             dependencies=[Depends(require_token)])
def stop_reference(controller=Depends(get_acquisition)):
    """Stop whatever is active; idempotent (returns ``null`` when nothing was running)."""
    return controller.stop()


@router.post("/audio/start", dependencies=[Depends(require_token)])
def start_audio_capture(controller=Depends(get_acquisition)) -> dict:
    """Begin collecting the device microphone (AUDIO_BLOCK frames) during a session."""
    from app.acquisition.audio_capture import AudioCaptureActive, AudioCaptureUnavailable

    try:
        controller.start_audio_capture()
    except AudioCaptureUnavailable as exc:
        raise ApiError(409, "NO_ACTIVE_SESSION", str(exc)) from exc
    except AudioCaptureActive as exc:
        raise ApiError(409, "SESSION_ACTIVE", str(exc)) from exc
    return {"capturing": True}


@router.post("/audio/stop", dependencies=[Depends(require_token)])
def stop_audio_capture(controller=Depends(get_acquisition)) -> dict:
    """Close the capture and store the take as a WAV the examination can use."""
    from app.services import science_services as ss

    take = controller.stop_audio_capture()
    if take is None:
        raise ApiError(409, "NO_ACTIVE_SESSION", "no audio capture is running")
    if not take["samples"]:
        raise ApiError(
            422,
            "AUDIO_EMPTY",
            "the device sent no audio frames; check the microphone wiring and that I2S audio is enabled",
        )

    uploads = ss.uploads_dir()
    uploads.mkdir(parents=True, exist_ok=True)
    name = f"esp32-mic-{uuid.uuid4().hex[:8]}.wav"
    dest = uploads / name
    with wave.open(str(dest), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(int(take["sample_rate_hz"]))
        out.writeframes(take["samples"])
    digest = hashlib.sha256(dest.read_bytes()).hexdigest()
    return {
        "audio_path": str(dest),
        "sha256": digest,
        "size_bytes": dest.stat().st_size,
        "original_name": name,
        "sample_rate_hz": take["sample_rate_hz"],
        "duration_s": take["duration_s"],
        "blocks": take["blocks"],
        "gaps": take["gaps"],
        "data_kind": "measured",
    }
