"""Report generation, lookup and on-disk layout (batch E4-Q).

Layout: ``<data root>/reports/<analysis_id>/{report_en.json, report_ne.json, manifest.json}``.
A report is a *derivative* of the stored artifacts: regenerating it never changes the
science, and a missing or corrupt report is always rebuildable with
``ReportService.generate``.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Optional

from app.core.paths import get_data_root
from app.database.repositories import canonical_json, sha256_text
from app.reports.builder import build_report
from app.schemas.platform import ArtifactRef, EvidenceManifest, ReportDocument, ReportManifest
from app.schemas.science import (
    EditResult, ExtractionResult, FinalResult, MatchResult, QualityResult, ReferenceResult,
)
from app.services.result_store import ResultStore, ResultNotFound

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.database.engine import Database

logger = logging.getLogger(__name__)

_ARTIFACTS = (
    ("quality", QualityResult),
    ("extraction", ExtractionResult),
    ("reference", ReferenceResult),
    ("match", MatchResult),
    ("edits", EditResult),
    ("final", FinalResult),
)
Lang = Literal["en", "ne"]


class ReportNotFound(KeyError):
    """No report (or no underlying artifact) for that analysis id."""


def reports_dir() -> Path:
    """``<data root>/reports`` — resolved at call time so ``SAMAY_DATA_ROOT`` is honoured."""
    return get_data_root() / "reports"


class ReportService:
    """Deterministic reports: no LLM, no retries, no network."""

    def __init__(
        self,
        store: ResultStore,
        db: Optional["Database"] = None,
        evidence=None,
        *,
        root: Optional[Path] = None,
        clock=lambda: datetime.now(timezone.utc),
    ) -> None:
        self._store = store
        self._db = db
        self._evidence = evidence
        self._root = root
        self._clock = clock
        self._lock = threading.RLock()

    # -- paths ---------------------------------------------------------------
    def _base(self) -> Path:
        return Path(self._root) if self._root is not None else reports_dir()

    def _dir(self, analysis_id: str) -> Path:
        if not analysis_id or "/" in analysis_id or "\\" in analysis_id or ".." in analysis_id:
            raise ReportNotFound(analysis_id)
        return self._base() / analysis_id

    def _path(self, analysis_id: str, name: str) -> Path:
        return self._dir(analysis_id) / name

    # -- generation ----------------------------------------------------------
    def generate(self, analysis_id: str, *, now: Optional[datetime] = None) -> ReportManifest:
        """Build both language variants and the manifest; idempotent for the same artifacts."""
        self._dir(analysis_id)  # reject path-like ids before touching the store
        created = (now or self._clock()).astimezone(timezone.utc)
        artifacts: dict[str, object] = {}
        for name, model_cls in _ARTIFACTS:
            if not self._store.exists(analysis_id, name):
                continue
            try:
                artifacts[name] = self._store.load(analysis_id, name, model_cls)  # type: ignore[arg-type]
            except (ResultNotFound, ValueError):
                continue
        final: Optional[FinalResult] = artifacts.get("final")  # type: ignore[assignment]
        if final is None:
            raise ReportNotFound(f"no final result stored for {analysis_id}")

        evidence: Optional[EvidenceManifest] = None
        if self._evidence is not None and final.evidence_id:
            try:
                evidence = self._evidence.get(final.evidence_id)
            except Exception:  # noqa: BLE001 - a missing record must not block the report
                logger.info("evidence %s unavailable for the report", final.evidence_id)

        hashes = {name: _digest(model) for name, model in artifacts.items()}
        documents: dict[str, ReportDocument] = {}
        for lang in ("en", "ne"):
            documents[lang] = build_report(
                final=final,
                quality=artifacts.get("quality"),  # type: ignore[arg-type]
                extraction=artifacts.get("extraction"),  # type: ignore[arg-type]
                match=artifacts.get("match"),  # type: ignore[arg-type]
                edits=artifacts.get("edits"),  # type: ignore[arg-type]
                reference=artifacts.get("reference"),  # type: ignore[arg-type]
                evidence=evidence,
                artifact_hashes=hashes,
                lang=lang,  # type: ignore[arg-type]
                now=created,
            )

        refs: list[ArtifactRef] = []
        with self._lock:
            directory = self._dir(analysis_id)
            directory.mkdir(parents=True, exist_ok=True)
            for lang, document in documents.items():
                payload = document.model_dump_json()
                path = self._path(analysis_id, f"report_{lang}.json")
                _atomic_write(path, payload)
                refs.append(_ref(analysis_id, f"report_{lang}", path, payload, created))
        refs_sorted = sorted(refs, key=lambda r: r.name)
        manifest_payload = canonical_json([r.model_dump(mode="json") for r in refs_sorted])
        manifest = ReportManifest(
            analysis_id=analysis_id,
            created_utc=created,
            artifacts=refs_sorted,
            manifest_sha256=sha256_text(manifest_payload),
        )
        with self._lock:
            path = self._path(analysis_id, "manifest.json")
            _atomic_write(path, manifest.model_dump_json())
        self._register(analysis_id, refs_sorted + [_ref(analysis_id, "manifest", path, manifest.model_dump_json(), created)])
        return manifest

    # -- lookup --------------------------------------------------------------
    def exists(self, analysis_id: str, lang: Lang = "en") -> bool:
        return self._path(analysis_id, f"report_{lang}.json").is_file()

    def get(self, analysis_id: str, lang: Lang = "en") -> ReportDocument:
        if lang not in ("en", "ne"):
            raise ValueError(f"unsupported language {lang!r}")
        path = self._path(analysis_id, f"report_{lang}.json")
        if not path.is_file():
            raise ReportNotFound(f"no {lang} report for {analysis_id}")
        try:
            return ReportDocument.model_validate_json(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001 - a corrupt file is a missing report
            raise ReportNotFound(f"report_{lang}.json is unreadable: {exc}") from exc

    def manifest(self, analysis_id: str) -> ReportManifest:
        path = self._path(analysis_id, "manifest.json")
        if not path.is_file():
            raise ReportNotFound(f"no report manifest for {analysis_id}")
        return ReportManifest.model_validate_json(path.read_text(encoding="utf-8"))

    def markdown(self, analysis_id: str, lang: Lang = "en") -> str:
        return self.get(analysis_id, lang).text_markdown

    def as_json(self, analysis_id: str, lang: Lang = "en") -> str:
        return self.get(analysis_id, lang).model_dump_json(indent=2)

    def ensure(self, analysis_id: str) -> ReportManifest:
        """Return the manifest, generating the report only when it is missing."""
        try:
            return self.manifest(analysis_id)
        except ReportNotFound:
            return self.generate(analysis_id)

    # -- persistence helpers --------------------------------------------------
    def _register(self, analysis_id: str, refs: list[ArtifactRef]) -> None:
        if self._db is None:
            return
        from app.database import repositories as repo
        from app.schemas.platform import AuditEvent

        try:
            with self._db.session() as session:
                for ref in refs:
                    repo.upsert_artifact(session, ref)
                repo.append_audit(session, AuditEvent(
                    event_utc=self._clock(), actor="report_service", action="report.generated",
                    object_type="analysis", object_id=analysis_id,
                    details={"artifacts": [r.name for r in refs]},
                ))
        except Exception:  # noqa: BLE001 - the files are already on disk
            logger.warning("could not register the report artifacts of %s", analysis_id, exc_info=True)


def _digest(model) -> str:
    return hashlib.sha256(canonical_json(model.model_dump(mode="json")).encode("utf-8")).hexdigest()


def _ref(analysis_id: str, name: str, path: Path, payload: str, created: datetime) -> ArtifactRef:
    return ArtifactRef(
        analysis_id=analysis_id,
        name=name,
        relative_path="/".join(("results", analysis_id, path.name)),
        sha256=hashlib.sha256(payload.encode("utf-8")).hexdigest(),
        size_bytes=len(payload.encode("utf-8")),
        artifact_type="markdown" if name.endswith(".md") else "json",
        created_utc=created,
    )


def _atomic_write(path: Path, payload: str) -> None:
    tmp: Optional[str] = None
    try:
        with tempfile.NamedTemporaryFile("w", dir=path.parent, suffix=".tmp", delete=False,
                                         encoding="utf-8") as fh:
            tmp = fh.name
            fh.write(payload)
        os.replace(tmp, path)
    finally:
        if tmp and os.path.exists(tmp):  # pragma: no cover - cleanup on failure
            try:
                os.unlink(tmp)
            except OSError:
                pass


def dump_json(document: ReportDocument) -> str:
    """Canonical JSON for an API response (stable key order, no NaN)."""
    return json.dumps(document.model_dump(mode="json"), ensure_ascii=False, sort_keys=True)
