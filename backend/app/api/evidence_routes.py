"""Evidence routes (batch E5-Q): upload, list, read, verify, audio."""
from __future__ import annotations

from datetime import datetime
from typing import Iterator, Optional

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import StreamingResponse

from app.api.deps import get_evidence_service, require_token
from app.api.errors import ApiError
from app.api.ids import safe_id
from app.api.ranges import ranged as _ranged
from app.schemas.platform import EvidenceManifest

router = APIRouter(prefix="/api/evidence", tags=["evidence"])

_CHUNK = 1024 * 1024
_MAX_FREE_TEXT = 4000  # operator free text is display-only; cap it instead of storing megabytes


def _text(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = "".join(ch for ch in str(value) if ch == "\n" or ch == "\t" or ch.isprintable())
    return cleaned[:_MAX_FREE_TEXT]


def _chunks(handle) -> Iterator[bytes]:
    while True:
        block = handle.read(_CHUNK)
        if not block:
            return
        yield block


def _parse_start(raw: Optional[str]) -> Optional[datetime]:
    if raw is None or not str(raw).strip():
        return None
    try:
        parsed = datetime.fromisoformat(str(raw).strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ApiError(422, "INVALID_REQUEST", "recording_start_utc must be ISO-8601") from exc
    if parsed.tzinfo is None:
        raise ApiError(422, "INVALID_REQUEST", "recording_start_utc needs a timezone")
    return parsed


@router.post("/upload", response_model=EvidenceManifest, status_code=201,
             dependencies=[Depends(require_token)])
def upload_evidence(
    file: UploadFile = File(...),
    consent_recorded: bool = Form(...),
    consent_note: Optional[str] = Form(None),
    recording_start_utc: Optional[str] = Form(None),
    clock_uncertainty_ms: Optional[float] = Form(None),
    recorder_device: Optional[str] = Form(None),
    environment: Optional[str] = Form(None),
    source_distance_m: Optional[float] = Form(None),
    notes: Optional[str] = Form(None),
    service=Depends(get_evidence_service),
) -> EvidenceManifest:
    from app.evidence.validation import sanitize_filename

    start = _parse_start(recording_start_utc)
    try:
        return service.ingest(
            chunks=_chunks(file.file),
            original_filename=sanitize_filename(file.filename or "upload.wav"),
            consent_recorded=bool(consent_recorded),
            consent_note=_text(consent_note),
            recording_start_utc=start,
            clock_uncertainty_ms=clock_uncertainty_ms,
            recorder_device=_text(recorder_device),
            environment=_text(environment),
            source_distance_m=source_distance_m,
            notes=_text(notes),
            source="upload",
            transfer_method="http_upload",
        )
    finally:
        file.file.close()


@router.get("", response_model=list[EvidenceManifest])
def list_evidence(limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0),
                  service=Depends(get_evidence_service)) -> list[EvidenceManifest]:
    return service.list(limit=limit, offset=offset)


@router.get("/{evidence_id}", response_model=EvidenceManifest)
def get_evidence(evidence_id: str, service=Depends(get_evidence_service)) -> EvidenceManifest:
    return service.get(safe_id(evidence_id, "evidence id"))


@router.post("/{evidence_id}/verify", dependencies=[Depends(require_token)])
def verify_evidence(evidence_id: str, service=Depends(get_evidence_service)) -> dict:
    result = service.verify(safe_id(evidence_id, "evidence id"))
    checked = result.get("checked_utc")
    return {
        "ok": bool(result.get("ok")),
        "sha256_expected": result.get("sha256_expected"),
        "sha256_actual": result.get("sha256_actual"),
        "checked_utc": checked.isoformat() if hasattr(checked, "isoformat") else checked,
    }


@router.get("/{evidence_id}/audio")
def evidence_audio(evidence_id: str, request: Request, service=Depends(get_evidence_service)):
    path = service.audio_path(safe_id(evidence_id, "evidence id"))
    if not path.is_file():
        raise ApiError(404, "EVIDENCE_NOT_FOUND", "the working copy is missing")
    media = {".wav": "audio/wav", ".flac": "audio/flac"}.get(path.suffix.lower(),
                                                             "application/octet-stream")
    response = _ranged(path, request, media)
    if isinstance(response, StreamingResponse):
        response.headers["Content-Disposition"] = f'inline; filename="{path.name}"'
    return response
