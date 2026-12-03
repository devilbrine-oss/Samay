"""Advisory-model routes (batch E6-Q) + 4-pillar hybrid detection endpoint."""
from __future__ import annotations

import io
import tempfile
from pathlib import Path
from fastapi import APIRouter, File, HTTPException, UploadFile
import numpy as np
from scipy.io import wavfile

from app.dsp.audio_loader import decode_with_ffmpeg
from app.dsp.extraction import extract_enf_array
from app.dsp.types import AudioData
from app.physics.config import ExtractionConfig
from app.schemas.platform import ModelInfo
from app.schemas.science import HybridDetectionResult
from app.services.hybrid_detection import run_hybrid_detection
from app.services.ml_advisory import available_models

router = APIRouter(prefix="/api/science", tags=["science"])


@router.get("/models", response_model=list[ModelInfo])
def list_models() -> list[ModelInfo]:
    """Every carded model in ``data/models`` (empty list when there is none)."""
    return available_models()


@router.post("/hybrid-analyze", response_model=HybridDetectionResult)
async def hybrid_analyze_audio(
    file: UploadFile = File(...),
    reference_available: bool = False,
) -> HybridDetectionResult:
    """Run the 4-pillar hybrid detection & evidence fusion on an uploaded audio file."""
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty audio upload.")
    try:
        try:
            import soundfile as sf  # type: ignore[import-not-found]

            samples, fs_hz = sf.read(io.BytesIO(raw), dtype="float64", always_2d=False)
        except ImportError:
            fs_hz, data = wavfile.read(io.BytesIO(raw))
            arr = np.asarray(data)
            if np.issubdtype(arr.dtype, np.integer):
                info = np.iinfo(arr.dtype)
                samples = arr.astype(np.float64) / max(abs(info.min), info.max)
            else:
                samples = arr.astype(np.float64)
    except Exception as exc:  # noqa: BLE001
        # Fall back to ffmpeg for .mp3 / .m4a / .ogg / compressed containers when available.
        try:
            with tempfile.TemporaryDirectory() as td:
                suffix = Path(file.filename or "upload.bin").suffix or ".bin"
                src = Path(td) / f"in{suffix}"
                out = Path(td) / "out.wav"
                src.write_bytes(raw)
                decode_with_ffmpeg(src, out)
                import soundfile as sf  # type: ignore[import-not-found]
                samples, fs_hz = sf.read(str(out), dtype="float64", always_2d=False)
        except Exception as ff_exc:  # noqa: BLE001
            raise HTTPException(status_code=400, detail=f"Could not decode audio: {type(exc).__name__}") from ff_exc

    mono = np.mean(samples, axis=1) if np.asarray(samples).ndim > 1 else np.asarray(samples, dtype=np.float64)
    duration_s = len(mono) / float(fs_hz) if fs_hz > 0 else 0.0
    fused_trace = None
    harmonic_traces = None
    if duration_s >= 2.0 and fs_hz >= 400:
        try:
            audio_data = AudioData(
                samples=mono,
                sample_rate_hz=float(fs_hz),
                n_channels_original=1,
                channel_used="0",
                duration_s=duration_s,
                source_path=file.filename or "upload.wav",
            )
            ext = extract_enf_array(audio_data, ExtractionConfig())
            fused_trace = ext.fused
            harmonic_traces = ext.harmonic_traces
        except Exception:  # noqa: BLE001
            fused_trace = None
            harmonic_traces = None

    return run_hybrid_detection(
        mono,
        float(fs_hz),
        fused_trace=fused_trace,
        harmonic_traces=harmonic_traces,
        reference_available=reference_available,
    )
