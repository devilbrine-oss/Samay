"""Engineer-02 science routes (CONTRACT §4, batch B5)."""
from __future__ import annotations

import hashlib
import json
import math
import uuid
from datetime import datetime, timezone
from pathlib import Path

import soundfile as sf
from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import ValidationError

from app.schemas.science import (
    EditResult, ExtractionResult, FinalResult, JobStatus, MatchResult,
    QualityResult, ReferenceResult,
)
from app.physics.config import ExtractionConfig
from app.schemas.api import (
    DemoScenario, ExamineRequest, ReferenceTraceWindow, SpectrogramView, UploadAudioResponse,
)
from app.api.deps import get_jobs, get_store
from app.api.errors import ApiError
from app.services import science_services as ss
from app.services.jobs import JobManager
from app.services.result_store import ResultNotFound, ResultStore

router = APIRouter()

_MAX_UPLOAD = 200 * 1024 * 1024
_CHUNK = 1024 * 1024
_MEDIA = {".wav": "audio/wav", ".flac": "audio/flac"}


def _validate_request(req: ExamineRequest) -> None:
    try:
        ss.resolve_data_path(req.audio_path)
        ss.resolve_data_path(req.reference_source)
        ss.build_configs(req)
    except ss.EngineError as exc:
        raise ApiError(400 if exc.code == "PATH_NOT_ALLOWED" else 422, exc.code, exc.message) from exc


@router.post("/api/science/examine", response_model=JobStatus, status_code=202)
def examine(req: ExamineRequest, jobs: JobManager = Depends(get_jobs)) -> JobStatus:
    _validate_request(req)
    return jobs.submit_examination(req)


@router.get("/api/science/jobs/{analysis_id}", response_model=JobStatus)
def get_job(analysis_id: str, jobs: JobManager = Depends(get_jobs)) -> JobStatus:
    try:
        return jobs.get(analysis_id)
    except KeyError as exc:
        raise ApiError(404, "ANALYSIS_NOT_FOUND", f"unknown analysis {analysis_id}") from exc


def _artifact(analysis_id: str, name: str, model_cls, store: ResultStore):
    if not (store.exists(analysis_id, "job") or store.exists(analysis_id, "request")):
        raise ApiError(404, "ANALYSIS_NOT_FOUND", f"unknown analysis {analysis_id}")
    try:
        return store.load(analysis_id, name, model_cls)
    except ResultNotFound as exc:
        raise ApiError(404, "RESULT_NOT_READY", f"{name} not available yet") from exc


@router.get("/api/analysis/{analysis_id}/quality", response_model=QualityResult)
def get_quality(analysis_id: str, store: ResultStore = Depends(get_store)):
    return _artifact(analysis_id, "quality", QualityResult, store)


@router.get("/api/analysis/{analysis_id}/extraction", response_model=ExtractionResult)
def get_extraction(analysis_id: str, store: ResultStore = Depends(get_store)):
    return _artifact(analysis_id, "extraction", ExtractionResult, store)


@router.get("/api/analysis/{analysis_id}/trace", response_model=ExtractionResult)
def get_trace(analysis_id: str, store: ResultStore = Depends(get_store)):
    """Contract §4 name for the same artifact as /extraction."""
    return _artifact(analysis_id, "extraction", ExtractionResult, store)


@router.get("/api/analysis/{analysis_id}/reference", response_model=ReferenceResult)
def get_reference(analysis_id: str, store: ResultStore = Depends(get_store)):
    return _artifact(analysis_id, "reference", ReferenceResult, store)


@router.get("/api/analysis/{analysis_id}/match", response_model=MatchResult)
def get_match(analysis_id: str, store: ResultStore = Depends(get_store)):
    return _artifact(analysis_id, "match", MatchResult, store)


@router.get("/api/analysis/{analysis_id}/edits", response_model=EditResult)
def get_edits(analysis_id: str, store: ResultStore = Depends(get_store)):
    return _artifact(analysis_id, "edits", EditResult, store)


@router.get("/api/analysis/{analysis_id}/final", response_model=FinalResult)
def get_final(analysis_id: str, store: ResultStore = Depends(get_store)):
    return _artifact(analysis_id, "final", FinalResult, store)


@router.get("/api/science/demo-scenarios", response_model=list[DemoScenario])
def demo_scenarios() -> list[DemoScenario]:
    return ss.list_demo_scenarios()


@router.get("/api/science/spectrogram", response_model=SpectrogramView)
def spectrogram(audio_path: str = Query(...), harmonic: int = Query(1, ge=1)):
    try:
        return ss.spectrogram_view(audio_path, harmonic, ExtractionConfig())
    except ss.EngineError as exc:
        raise ApiError(400, exc.code, exc.message) from exc


@router.post("/api/science/upload-audio", response_model=UploadAudioResponse)
async def upload_audio(file: UploadFile = File(...)) -> UploadAudioResponse:
    original = file.filename or "upload"
    ext = Path(original).suffix.lower()
    if ext not in _MEDIA:
        raise ApiError(400, "UNSUPPORTED_AUDIO", "only .wav and .flac are accepted")
    uploads = ss.uploads_dir()
    uploads.mkdir(parents=True, exist_ok=True)
    dest = uploads / f"{uuid.uuid4()}{ext}"  # never trust the client filename for the path
    sha, size = hashlib.sha256(), 0
    try:
        with dest.open("wb") as out:
            while chunk := await file.read(_CHUNK):
                size += len(chunk)
                if size > _MAX_UPLOAD:
                    raise ApiError(413, "FILE_TOO_LARGE", "upload exceeds 200 MB")
                sha.update(chunk)
                out.write(chunk)
        try:
            sf.info(str(dest))
        except Exception as exc:  # noqa: BLE001
            raise ApiError(400, "DECODE_FAILURE", "uploaded file is not decodable audio") from exc
    except Exception:
        dest.unlink(missing_ok=True)
        raise
    return UploadAudioResponse(audio_path=str(dest), sha256=sha.hexdigest(), size_bytes=size, original_name=original)


def _ranged(path: Path, request: Request, media_type: str):
    """FileResponse with manual single-range support (206) so WaveSurfer can seek."""
    size = path.stat().st_size
    range_header = request.headers.get("range")
    if not range_header:
        return FileResponse(path, media_type=media_type, headers={"Accept-Ranges": "bytes"})
    try:
        unit, spec = range_header.split("=", 1)
        start_s, end_s = spec.split("-", 1)
        start = int(start_s) if start_s else 0
        end = int(end_s) if end_s else size - 1
        if unit.strip() != "bytes" or start < 0 or end >= size or start > end:
            raise ValueError
    except ValueError:
        return StreamingResponse(iter(()), status_code=416, headers={"Content-Range": f"bytes */{size}"})
    length = end - start + 1

    def stream():
        with path.open("rb") as fh:
            fh.seek(start)
            remaining = length
            while remaining:
                chunk = fh.read(min(_CHUNK, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    return StreamingResponse(stream(), status_code=206, media_type=media_type, headers={
        "Content-Range": f"bytes {start}-{end}/{size}", "Accept-Ranges": "bytes", "Content-Length": str(length),
    })


@router.get("/api/analysis/{analysis_id}/audio")
def get_audio(analysis_id: str, request: Request, store: ResultStore = Depends(get_store)):
    req = _artifact(analysis_id, "request", ExamineRequest, store)
    try:
        path = ss.resolve_data_path(req.audio_path)
    except ss.EngineError as exc:
        raise ApiError(400, exc.code, exc.message) from exc
    if not path.is_file():
        raise ApiError(404, "RESULT_NOT_READY", "audio file missing")
    return _ranged(path, request, _MEDIA.get(path.suffix.lower(), "application/octet-stream"))


@router.get("/api/reference/{session_id}/trace", response_model=ReferenceTraceWindow)
def reference_trace(session_id: str, start: str | None = Query(None), end: str | None = Query(None)):
    from app.services.result_store import _validate
    try:
        _validate(session_id, "reference")
    except ValueError as exc:
        raise ApiError(400, "INVALID_REQUEST", str(exc)) from exc
    path = ss.reference_cache_path(session_id)
    if not path.is_file():
        raise ApiError(404, "RESULT_NOT_READY", f"no processed reference for {session_id}")
    ref = ReferenceResult.model_validate(json.loads(path.read_text(encoding="utf-8")))
    tr = ref.trace
    t0 = tr.t0_utc
    try:
        start_dt = datetime.fromisoformat(start) if start else None
        end_dt = datetime.fromisoformat(end) if end else None
    except ValueError as exc:
        raise ApiError(422, "INVALID_REQUEST", "start/end must be ISO-8601 UTC") from exc
    idx = list(range(len(tr.t_s)))
    if t0 is not None and (start_dt or end_dt):
        def _ts(i):
            return t0.timestamp() + tr.t_s[i]
        if start_dt:
            idx = [i for i in idx if _ts(i) >= start_dt.timestamp()]
        if end_dt:
            idx = [i for i in idx if _ts(i) < end_dt.timestamp()]
    if len(idx) > 10_000:  # uniform stride, no interpolation
        step = math.ceil(len(idx) / 10_000)
        idx = idx[::step]
    freq = [tr.freq_hz[i] if tr.valid[i] else None for i in idx]
    return ReferenceTraceWindow(
        session_id=session_id, t0_utc=t0, step_s=tr.step_s, harmonic=tr.harmonic,
        data_kind=ref.data_kind, source_kind=ref.source_kind,
        t_s=[tr.t_s[i] for i in idx], freq_hz=freq, valid=[tr.valid[i] for i in idx],
        n_points=len(idx), window_start=start_dt, window_end=end_dt,
    )
