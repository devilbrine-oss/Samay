"""Service orchestrating the 4-pillar hybrid detection & evidence fusion."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import numpy as np

from app.detection.hf_residual import analyze_hf_residual
from app.detection.prosodic import analyze_prosodic_stream
from app.detection.ssl_stream import SslStreamClassifier, analyze_ssl_stream
from app.detection.stream_types import StreamEvidence
from app.dsp.types import FrequencyTrace
from app.ml.enf_features import EnfStreamClassifier, analyze_enf_stream
from app.ml.fusion_ensemble import HybridEvidenceFusion
from app.schemas.science import HybridDetectionResult, StreamEvidenceModel


def _clean_features(feats: dict[str, float]) -> dict[str, Optional[float]]:
    out: dict[str, Optional[float]] = {}
    for k, v in feats.items():
        try:
            fv = float(v)
            out[k] = fv if np.isfinite(fv) else None
        except (TypeError, ValueError):
            out[k] = None
    return out


def _to_schema(ev: StreamEvidence) -> StreamEvidenceModel:
    return StreamEvidenceModel(
        stream_name=ev.stream_name,
        applicable=ev.applicable,
        score=float(ev.score) if ev.score is not None and np.isfinite(ev.score) else None,
        confidence=float(ev.confidence) if np.isfinite(ev.confidence) else 0.0,
        weight_hint=float(ev.weight_hint),
        abstention_reason=ev.abstention_reason,
        features=_clean_features(ev.features),
        explanations=list(ev.explanations),
    )


def run_hybrid_detection(
    samples: np.ndarray,
    fs_hz: float,
    *,
    fused_trace: Optional[FrequencyTrace] = None,
    harmonic_traces: Optional[dict[int | str, FrequencyTrace]] = None,
    reference_available: bool = False,
    evidence_id: Optional[str] = None,
    enf_classifier: Optional[EnfStreamClassifier] = None,
    ssl_classifier: Optional[SslStreamClassifier] = None,
    onnx_model_path: Optional[Path] = None,
    fusion: Optional[HybridEvidenceFusion] = None,
) -> HybridDetectionResult:
    """Run Pillars 1–4 and fuse them into a calibrated ``HybridDetectionResult``."""
    p1 = analyze_enf_stream(
        fused_trace,
        harmonic_traces,
        classifier=enf_classifier,
        reference_available=reference_available,
    )
    p2 = analyze_hf_residual(samples, fs_hz)
    p3 = analyze_ssl_stream(
        samples,
        fs_hz,
        classifier=ssl_classifier,
        onnx_model_path=onnx_model_path,
    )
    p4 = analyze_prosodic_stream(samples, fs_hz)

    engine = fusion or HybridEvidenceFusion()
    decision = engine.fuse([p1, p2, p3, p4])

    return HybridDetectionResult(
        evidence_id=evidence_id,
        assessment=decision.assessment,
        fused_score=(
            float(decision.fused_score)
            if decision.fused_score is not None and np.isfinite(decision.fused_score)
            else None
        ),
        confidence=float(decision.confidence),
        inter_stream_agreement=float(decision.inter_stream_agreement),
        active_streams=decision.active_streams,
        abstained_streams=decision.abstained_streams,
        stream_weights=decision.stream_weights,
        inconclusive_reasons=decision.inconclusive_reasons,
        streams=[_to_schema(s) for s in decision.streams],
    )
