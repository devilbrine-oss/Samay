"""Reference session lifecycle: ids, directories, database rows, audit (batch E3-Q).

One session at a time. A session that is still ``active`` but has no live
ingestor is an orphan (the process died); ``recover_orphans`` marks it
``aborted`` at startup rather than pretending it finished.
"""
from __future__ import annotations

import json
import logging
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

from app.acquisition.reference_ingest import ReferenceIngestor, _write_json_atomic
from app.core.ids import new_session_id
from app.core.paths import get_data_root, reference_dir
from app.schemas.platform import AuditEvent, ReferenceSessionInfo

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.database.engine import Database

logger = logging.getLogger(__name__)

DEFAULT_MIN_FREE_BYTES = 500 * 1024 * 1024


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def relative_to_root(path: Path) -> str:
    """POSIX path relative to the data root (the only path form stored anywhere)."""
    try:
        return Path(path).resolve().relative_to(get_data_root()).as_posix()
    except ValueError as exc:
        raise ValueError(f"{path} is outside the data root") from exc


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse(dt: Any) -> Optional[datetime]:
    if not dt:
        return None
    if isinstance(dt, datetime):
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    try:
        return datetime.fromisoformat(str(dt).replace("Z", "+00:00"))
    except ValueError:
        return None


class SessionManager:
    """Owns the active ingestor and mirrors every session into the database."""

    def __init__(self, db: Optional["Database"] = None, min_free_bytes: int = DEFAULT_MIN_FREE_BYTES) -> None:
        self._db = db
        self.min_free_bytes = int(min_free_bytes)
        self._lock = threading.RLock()
        self._active_id: Optional[str] = None
        self._ingestor: Optional[ReferenceIngestor] = None
        self._active_info: Optional[ReferenceSessionInfo] = None

    # -- infrastructure -------------------------------------------------------
    def _database(self) -> Optional["Database"]:
        if self._db is None:
            try:
                from app.database.engine import get_database

                self._db = get_database()
            except Exception:  # noqa: BLE001 - sessions still work without a DB
                logger.warning("no database available for session management", exc_info=True)
                return None
        return self._db

    def _audit(self, action: str, session_id: str, details: dict[str, Any]) -> None:
        db = self._database()
        if db is None:
            return
        from app.database import repositories as repo

        try:
            with db.session() as session:
                repo.append_audit(session, AuditEvent(
                    event_utc=utcnow(), actor="receiver", action=action,
                    object_type="reference_session", object_id=session_id, details=details,
                ))
        except Exception:  # noqa: BLE001
            logger.warning("could not audit %s", action, exc_info=True)

    def _store(self, info: ReferenceSessionInfo) -> None:
        db = self._database()
        if db is None:
            return
        from app.database import repositories as repo

        try:
            with db.session() as session:
                repo.upsert_reference_session(session, info)
        except Exception:  # noqa: BLE001
            logger.warning("could not persist reference session %s", info.session_id, exc_info=True)

    # -- lifecycle ------------------------------------------------------------
    def start_session(
        self,
        *,
        source: str,
        device_id: str,
        firmware_version: str,
        fs_nominal_hz: float,
        block_samples: int,
        data_kind: str,
        **manifest_kwargs: Any,
    ) -> tuple[ReferenceSessionInfo, ReferenceIngestor]:
        """Create a session directory + ingestor. Raises ``RuntimeError`` if one is active."""
        with self._lock:
            if self._ingestor is not None and not self._ingestor.closed:
                raise RuntimeError(f"a reference session is already active ({self._active_id})")
            free = shutil.disk_usage(str(get_data_root())).free
            if free < self.min_free_bytes:
                raise RuntimeError(
                    f"not enough free disk space: {free} bytes < {self.min_free_bytes} required"
                )
            session_id = new_session_id()
            directory = reference_dir() / session_id
            ingestor = ReferenceIngestor(
                directory,
                session_id=session_id,
                device_id=device_id,
                firmware_version=firmware_version,
                fs_nominal_hz=fs_nominal_hz,
                block_samples=block_samples,
                data_kind=data_kind,
                **manifest_kwargs,
            )
            info = ReferenceSessionInfo(
                session_id=session_id,
                device_id=device_id,
                source_kind="synthetic" if data_kind == "synthetic" else "measured_raw",
                data_kind=data_kind,
                start_utc=ingestor._start_utc,  # noqa: SLF001 - the ingestor owns the start time
                end_utc=None,
                n_blocks=0,
                n_samples=0,
                n_gaps=0,
                fs_nominal_hz=float(fs_nominal_hz),
                clock_sync_source=str(manifest_kwargs.get("clock_sync_source", "manual")),
                clock_uncertainty_ms=float(manifest_kwargs.get("clock_uncertainty_ms", 50.0)),
                status="active",
                path=relative_to_root(directory),
                calibration_id=manifest_kwargs.get("calibration_id"),
                created_utc=utcnow(),
            )
            self._active_id = session_id
            self._ingestor = ingestor
            self._active_info = info
            self._store(info)
            self._audit("reference.session.start", session_id, {
                "source": source, "device_id": device_id, "data_kind": data_kind,
                "fs_nominal_hz": float(fs_nominal_hz), "block_samples": int(block_samples),
            })
            return info, ingestor

    def stop_session(self, *, reason: str = "operator") -> ReferenceSessionInfo:
        """Close the ingestor, finalise the session and insert its block rows."""
        with self._lock:
            if self._ingestor is None or self._active_info is None:
                raise RuntimeError("no active reference session")
            ingestor = self._ingestor
            info = self._active_info
            stats = ingestor.close()
            directory = reference_dir() / info.session_id
            manifest: dict = {}
            try:
                manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):  # pragma: no cover
                logger.warning("could not read back manifest for %s", info.session_id, exc_info=True)
            final = info.model_copy(update={
                "end_utc": _parse(manifest.get("end_utc")) or utcnow(),
                "n_blocks": stats.blocks_written,
                "n_samples": stats.samples_written,
                "n_gaps": stats.blocks_lost + stats.rejected_blocks,
                "status": "closed" if reason == "operator" else "aborted",
            })
            self._store(final)
            self._insert_blocks(info.session_id, directory)
            self._ingestor = None
            self._active_id = None
            self._active_info = None
            self._audit("reference.session.stop", final.session_id, {
                "reason": reason, "blocks_written": stats.blocks_written,
                "samples_written": stats.samples_written, "blocks_lost": stats.blocks_lost,
                "duplicates_dropped": stats.duplicates_dropped,
                "out_of_order_dropped": stats.out_of_order_dropped,
                "resets": stats.resets, "status": final.status,
            })
            return final

    def _insert_blocks(self, session_id: str, directory: Path) -> None:
        db = self._database()
        if db is None:
            return
        rows: list[dict] = []
        try:
            with (directory / "blocks.jsonl").open("r", encoding="utf-8") as handle:
                for line in handle:
                    if line.strip():
                        rows.append(json.loads(line))
        except OSError:
            logger.warning("no blocks.jsonl for %s", session_id, exc_info=True)
            return
        if not rows:
            return
        from app.database import repositories as repo

        try:
            with db.session() as session:
                repo.add_reference_blocks(session, session_id, rows)
        except Exception:  # noqa: BLE001
            logger.warning("could not insert block rows for %s", session_id, exc_info=True)

    def heartbeat(self) -> None:
        """Write ``<session dir>/heartbeat.json`` atomically (called every 5 s)."""
        with self._lock:
            if self._ingestor is None or self._active_info is None:
                return
            stats = self._ingestor.stats
            payload = {"utc": _iso(utcnow()), "blocks_written": stats.blocks_written,
                       "last_seq": stats.last_seq, "session_id": self._active_info.session_id}
            _write_json_atomic(reference_dir() / self._active_info.session_id / "heartbeat.json", payload)

    def active(self) -> Optional[ReferenceSessionInfo]:
        with self._lock:
            return None if self._active_info is None else self._active_info

    # -- discovery ------------------------------------------------------------
    def _disk_sessions(self) -> dict[str, ReferenceSessionInfo]:
        out: dict[str, ReferenceSessionInfo] = {}
        base = reference_dir()
        if not base.is_dir():
            return out
        for folder in sorted(p for p in base.iterdir() if p.is_dir()):
            manifest_path = folder / "manifest.json"
            if not manifest_path.is_file():
                continue
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                data_kind = manifest.get("data_kind") or "measured"
                out[folder.name] = ReferenceSessionInfo(
                    session_id=str(manifest.get("session_id") or folder.name),
                    device_id=manifest.get("device_id"),
                    source_kind="synthetic" if data_kind == "synthetic" else "measured_raw",
                    data_kind=data_kind,
                    start_utc=_parse(manifest.get("start_utc")),
                    end_utc=_parse(manifest.get("end_utc")),
                    n_blocks=int((manifest.get("ingest") or {}).get("blocks_written", 0)),
                    n_samples=int((manifest.get("ingest") or {}).get("samples_written", 0)),
                    n_gaps=int((manifest.get("ingest") or {}).get("blocks_lost", 0)),
                    fs_nominal_hz=manifest.get("fs_nominal_hz"),
                    clock_sync_source=manifest.get("clock_sync_source"),
                    clock_uncertainty_ms=manifest.get("clock_uncertainty_ms"),
                    status="closed",
                    path=relative_to_root(folder),
                    calibration_id=manifest.get("calibration_id"),
                )
            except (OSError, ValueError):
                logger.warning("skipping unparsable reference session %s", folder, exc_info=True)
        return out

    def list_sessions(self) -> list[ReferenceSessionInfo]:
        """Database rows merged with sessions found only on disk (de-duplicated by id)."""
        merged: dict[str, ReferenceSessionInfo] = self._disk_sessions()
        db = self._database()
        if db is not None:
            from app.database import repositories as repo

            try:
                with db.session() as session:
                    for info in repo.list_reference_sessions(session, limit=500):
                        on_disk = merged.get(info.session_id)
                        if on_disk is not None and info.status != "active":
                            merged[info.session_id] = info.model_copy(
                                update={"path": on_disk.path or info.path,
                                        "n_blocks": info.n_blocks or on_disk.n_blocks}
                            )
                        else:
                            merged[info.session_id] = info
            except Exception:  # noqa: BLE001
                logger.warning("could not list database sessions", exc_info=True)
        active = self.active()
        if active is not None:
            merged[active.session_id] = active
        return sorted(merged.values(), key=lambda s: (s.start_utc or utcnow()), reverse=True)

    def recover_orphans(self) -> list[str]:
        """Mark DB sessions still ``active`` with no live ingestor as ``aborted``."""
        recovered: list[str] = []
        db = self._database()
        if db is None:
            return recovered
        from app.database import repositories as repo

        live = None if self._active_info is None else self._active_info.session_id
        try:
            with db.session() as session:
                for info in repo.list_reference_sessions(session, limit=500):
                    if info.status == "active" and info.session_id != live:
                        repo.upsert_reference_session(session, info.model_copy(
                            update={"status": "aborted", "end_utc": info.end_utc or utcnow()}
                        ))
                        recovered.append(info.session_id)
        except Exception:  # noqa: BLE001
            logger.warning("orphan recovery failed", exc_info=True)
            return recovered
        for session_id in recovered:
            self._audit("reference.session.recovered", session_id, {"status": "aborted"})
        return recovered
