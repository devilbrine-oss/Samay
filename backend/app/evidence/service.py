"""EvidenceService — intake orchestration with the database and the audit trail (batch E2).

The database is registered lazily so importing this module never opens a file
handle or a connection. ``ingest`` **fails loudly** when the database is
unavailable: silently accepting an upload that leaves no auditable record would
break evidence integrity, so the caller sees the error instead.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

from app.core.ids import is_valid_evidence_id
from app.core.paths import get_data_root
from app.database import repositories as repo
from app.evidence.intake import intake_audio, read_manifest
from app.evidence.storage import evidence_dir, from_relative, sha256_file
from app.evidence.validation import EvidenceError
from app.schemas.platform import AuditEvent, EvidenceManifest

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.database.engine import Database

logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class EvidenceService:
    """One instance per process; every operation opens its own short session."""

    def __init__(self, db: Optional["Database"] = None) -> None:
        self._db = db

    # -- infrastructure -------------------------------------------------------
    def _database(self) -> "Database":
        if self._db is None:
            from app.database.engine import get_database

            self._db = get_database()
        return self._db

    def _audit(self, session, action: str, evidence_id: str, details: dict[str, Any]) -> None:
        repo.append_audit(session, AuditEvent(
            event_utc=utcnow(), actor="api", action=action,
            object_type="evidence", object_id=evidence_id, details=details,
        ))

    # -- public API -----------------------------------------------------------
    def ingest(self, **kwargs: Any) -> EvidenceManifest:
        """Run the intake procedure, then persist the record and its audit event."""
        manifest = intake_audio(**kwargs)
        db = self._database()  # raises when the DB is unusable: never accept silently
        with db.session() as session:
            stored = repo.add_evidence(session, manifest)
            self._audit(session, "evidence.intake", stored.evidence_id, {
                "sha256": stored.sha256, "size_bytes": stored.size_bytes,
                "source": stored.source, "consent_recorded": stored.consent_recorded,
                "duplicate_of": stored.duplicate_of, "data_kind": stored.data_kind,
            })
        if stored.duplicate_of:
            logger.info("evidence %s duplicates %s (kept as a new record)",
                        stored.evidence_id, stored.duplicate_of)
        return stored

    def ingest_existing_file(self, path: Path, **kwargs: Any) -> EvidenceManifest:
        """Intake a file that already lives under the data root (demo/seed scripts)."""
        path = Path(path)
        kwargs.setdefault("original_filename", path.name)
        kwargs.setdefault("transfer_method", "local_copy")

        def chunks():
            with path.open("rb") as fh:
                for block in iter(lambda: fh.read(1024 * 1024), b""):
                    yield block

        return self.ingest(chunks=chunks(), **kwargs)

    def get(self, evidence_id: str) -> EvidenceManifest:
        """DB first; a manifest found only on disk is re-registered (self-healing)."""
        if not is_valid_evidence_id(evidence_id):
            raise EvidenceError("EVIDENCE_NOT_FOUND", f"unknown evidence {evidence_id}")
        db = self._database()
        with db.session() as session:
            manifest = repo.get_evidence(session, evidence_id)
            if manifest is not None:
                return manifest
        folder = evidence_dir(evidence_id)
        if folder.is_dir():
            try:
                manifest = read_manifest(folder)
            except (ValueError, OSError):
                logger.warning("evidence folder %s has no usable manifest", folder, exc_info=True)
            else:
                with db.session() as session:
                    if repo.get_evidence(session, manifest.evidence_id) is None:
                        repo.add_evidence(session, manifest)
                        self._audit(session, "evidence.reregistered", evidence_id,
                                    {"reason": "manifest found on disk but not in the database"})
                return manifest
        raise EvidenceError("EVIDENCE_NOT_FOUND", f"unknown evidence {evidence_id}")

    def list(self, limit: int = 100, offset: int = 0) -> list[EvidenceManifest]:
        """Evidence from the DB plus manifests found only on disk (legacy folders are skipped)."""
        db = self._database()
        with db.session() as session:
            rows = repo.list_evidence(session, limit=limit, offset=offset)
        known = {m.evidence_id for m in rows}
        if offset == 0:
            base = get_data_root() / "evidence"
            if base.is_dir():
                for folder in sorted(p for p in base.iterdir() if p.is_dir()):
                    if folder.name in known or not is_valid_evidence_id(folder.name):
                        if not (folder / "manifest.json").is_file():
                            logger.warning("skipping legacy evidence folder without manifest.json: %s", folder)
                        continue
                    try:
                        rows.append(read_manifest(folder))
                    except (ValueError, OSError):
                        logger.warning("skipping unreadable evidence folder: %s", folder, exc_info=True)
        return rows[: max(0, limit)] if limit else rows

    def verify(self, evidence_id: str) -> dict:
        """Re-hash the stored original. A mismatch is reported, never raised."""
        manifest = self.get(evidence_id)
        original = from_relative(manifest.original_path)
        checked = utcnow()
        actual = sha256_file(original) if original.is_file() else ""
        ok = bool(actual) and actual == manifest.sha256
        db = self._database()
        with db.session() as session:
            if not ok:
                repo.set_evidence_status(session, evidence_id, "rejected")
            self._audit(session, "evidence.verify", evidence_id, {
                "ok": ok, "sha256_expected": manifest.sha256, "sha256_actual": actual,
            })
        return {
            "ok": ok,
            "sha256_expected": manifest.sha256,
            "sha256_actual": actual,
            "checked_utc": checked,
        }

    def audio_path(self, evidence_id: str) -> Path:
        """The **working copy** the engine reads (always inside the data root)."""
        manifest = self.get(evidence_id)
        rel = manifest.working_copy_path or manifest.original_path
        return from_relative(rel)

    def original_path(self, evidence_id: str) -> Path:
        """The immutable original (always inside the data root)."""
        return from_relative(self.get(evidence_id).original_path)
