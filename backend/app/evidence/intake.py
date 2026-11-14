"""Evidence intake (CONTRACT v1.1 §2 / batch E2).

Pure filesystem work: preserve the original bytes, hash them, keep a byte-for-byte
working copy plus its sidecar, write the manifest. **No database access here** —
orchestration lives in ``app.evidence.service``.

Failure policy: any error removes the half-written evidence folder, so a failed
intake never leaves a record that looks usable.
"""
from __future__ import annotations

import json
import logging
import shutil
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from app.core.ids import new_evidence_id
from app.evidence.storage import (
    evidence_dir, make_read_only, sha256_file, stream_to_file, to_relative, write_atomic,
)
from app.evidence.validation import (
    MAX_UPLOAD_BYTES, EvidenceError, probe_audio, sanitize_filename, validate_extension,
)
from app.schemas.platform import EvidenceManifest
from app.schemas.science import DataKind

logger = logging.getLogger(__name__)


def _utc(value: Optional[datetime], field: str) -> Optional[datetime]:
    if value is None:
        return None
    if value.tzinfo is None:
        raise EvidenceError("INVALID_REQUEST", f"{field} must be timezone-aware (UTC)")
    return value.astimezone(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def intake_audio(
    *,
    chunks: Iterable[bytes],
    original_filename: str,
    consent_recorded: bool,
    consent_note: Optional[str] = None,
    recording_start_utc: Optional[datetime] = None,
    clock_uncertainty_ms: Optional[float] = None,
    recorder_device: Optional[str] = None,
    environment: Optional[str] = None,
    source_distance_m: Optional[float] = None,
    source: str = "upload",
    transfer_method: str = "http_upload",
    notes: Optional[str] = None,
    data_kind: DataKind = "measured",
    known_transformations: Optional[list[str]] = None,
    now: Optional[datetime] = None,
) -> EvidenceManifest:
    """Take one audio upload through the intake procedure and return its manifest.

    Raises:
        EvidenceError: ``CONSENT_REQUIRED``, ``UNSUPPORTED_AUDIO``, ``FILE_TOO_LARGE``,
            ``DECODE_FAILURE``, ``INVALID_REQUEST`` (naive datetime), ``INTEGRITY_FAILURE``.
    """
    if consent_recorded is not True:
        raise EvidenceError("CONSENT_REQUIRED", "consent_recorded must be true for an evidence upload")
    validate_extension(original_filename)
    recording_start = _utc(recording_start_utc, "recording_start_utc")
    created = _utc(now, "now") or datetime.now(timezone.utc)
    safe_name = sanitize_filename(original_filename)

    folder: Optional[Path] = None
    try:
        evidence_id = new_evidence_id(created)
        folder = evidence_dir(evidence_id)
        attempt = 0
        while folder.exists() and attempt < 5:  # the 16-bit suffix can collide
            evidence_id = new_evidence_id(created)
            folder = evidence_dir(evidence_id)
            attempt += 1
        if folder.exists():
            raise EvidenceError("INTEGRITY_FAILURE", "could not allocate a unique evidence id")
        folder.mkdir(parents=True)

        original = folder / "original" / safe_name
        sha256, size = stream_to_file(chunks, original, max_bytes=MAX_UPLOAD_BYTES)

        info = probe_audio(original)
        make_read_only(original)

        working = folder / "working" / safe_name
        working.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(original, working)  # byte-for-byte; never re-encode
        make_read_only(original)  # copy may have reset nothing, but keep it explicit

        sidecar = {
            "recorded_start_utc": None if recording_start is None else _iso(recording_start),
            "clock_uncertainty_ms": clock_uncertainty_ms,
            "data_kind": data_kind,
            "recording_device": recorder_device,
            "environment": environment,
            "source_distance_m": source_distance_m,
            "known_transformations": list(known_transformations or []),
        }
        write_atomic(working.with_name(working.name + ".meta.json"),
                     json.dumps(sidecar, indent=2, sort_keys=True).encode("utf-8"))

        manifest = EvidenceManifest(
            evidence_id=evidence_id,
            original_filename=str(original_filename)[:200],
            original_path=to_relative(original),
            working_copy_path=to_relative(working),
            size_bytes=size,
            sha256=sha256,
            codec=info["codec"],
            sample_rate_hz=info["sample_rate_hz"],
            n_channels=info["n_channels"],
            duration_s=info["duration_s"],
            bit_depth=info["bit_depth"],
            intake_utc=created,
            source=source,
            transfer_method=transfer_method,
            recorder_device=recorder_device,
            recording_start_utc=recording_start,
            clock_uncertainty_ms=clock_uncertainty_ms,
            environment=environment,
            source_distance_m=source_distance_m,
            consent_recorded=True,
            consent_note=consent_note,
            data_kind=data_kind,
            known_transformations=list(known_transformations or []),
            notes=notes,
            status="verified",
        )
        write_atomic(folder / "manifest.json", manifest.model_dump_json(indent=2).encode("utf-8"))

        if sha256_file(original) != sha256:
            raise EvidenceError("INTEGRITY_FAILURE", "stored original does not match its intake hash")
        return manifest
    except Exception:
        if folder is not None and folder.exists():
            try:
                for path in folder.rglob("*"):
                    if path.is_file():
                        path.chmod(0o666)
                shutil.rmtree(folder, ignore_errors=True)
            except OSError:  # pragma: no cover - cleanup is best effort
                logger.warning("could not clean up partial evidence folder %s", folder, exc_info=True)
        raise


def read_manifest(folder: Path) -> EvidenceManifest:
    """Load ``manifest.json`` of an evidence folder (``ValueError`` when absent/invalid)."""
    path = Path(folder) / "manifest.json"
    if not path.is_file():
        raise ValueError(f"no manifest.json in {folder}")
    return EvidenceManifest.model_validate(json.loads(path.read_text(encoding="utf-8")))
