"""Tests for the 4-pillar hybrid detection & calibrated evidence fusion."""
from __future__ import annotations

import io
import numpy as np
import pytest
from fastapi.testclient import TestClient
from scipy.io import wavfile

from app.detection.hf_residual import analyze_hf_residual
from app.detection.prosodic import analyze_prosodic_stream
from app.detection.ssl_stream import SslStreamClassifier, analyze_ssl_stream, extract_spectrotemporal_features
from app.detection.stream_types import StreamEvidence
from app.dsp.types import FrequencyTrace
from app.ml.enf_features import (
    ENF_STREAM_FEATURE_NAMES,
    EnfStreamClassifier,
    analyze_enf_stream,
    extract_enf_stream_features,
)
from app.ml.fusion_ensemble import HybridEvidenceFusion
from app.services.hybrid_detection import run_hybrid_detection


def _make_enf_trace(n: int = 60, *, std_hz: float = 0.02, valid_frac: float = 1.0, harmonic: int = 1) -> FrequencyTrace:
    rng = np.random.default_rng(42 + harmonic)
    t_s = np.arange(n, dtype=np.float64)
    freq = 50.0 + np.cumsum(rng.normal(0.0, std_hz * 0.25, size=n))
    valid = np.ones(n, dtype=bool)
    if valid_frac < 1.0:
        cutoff = int(n * valid_frac)
        valid[cutoff:] = False
        freq[~valid] = np.nan
    return FrequencyTrace(
        kind="audio_fused" if harmonic == 1 else "audio_harmonic",
        t_s=t_s,
        freq_hz=freq,
        sigma_hz=np.full(n, 0.005),
        quality=np.full(n, 0.9),
        valid=valid,
        step_s=1.0,
        harmonic=harmonic,
        snr_db=np.full(n, 15.0),
    )


def _make_speech_like_signal(fs_hz: int = 16000, duration_s: float = 2.5) -> np.ndarray:
    t = np.arange(int(fs_hz * duration_s), dtype=np.float64) / fs_hz
    rng = np.random.default_rng(7)
    # Slowly varying F0 around 140 Hz with jitter/shimmer and harmonics
    f0 = 140.0 + 12.0 * np.sin(2 * np.pi * 1.5 * t) + rng.normal(0.0, 0.8, size=t.size)
    phase = 2 * np.pi * np.cumsum(f0) / fs_hz
    sig = 0.4 * np.sin(phase) + 0.25 * np.sin(2 * phase) + 0.15 * np.sin(3 * phase) + 0.05 * np.sin(10 * phase)
    sig += rng.normal(0.0, 0.01, size=t.size)
    return sig


def test_pillar1_enf_features_and_classifier():
    fused = _make_enf_trace(60)
    harmonics = {2: _make_enf_trace(60, harmonic=2), 3: _make_enf_trace(60, harmonic=3)}
    feats = extract_enf_stream_features(fused, harmonics)
    assert len(feats) == len(ENF_STREAM_FEATURE_NAMES)
    assert np.isfinite(feats["enf_p25_hz"])
    assert np.isfinite(feats["enf_iqr_mhz"])
    assert np.isfinite(feats["enf_spectral_bandwidth_hz"])

    ev = analyze_enf_stream(fused, harmonics, reference_available=True)
    assert ev.applicable is True
    assert ev.score is not None and 0.0 <= ev.score <= 1.0
    assert len(ev.explanations) >= 1

    # Abstain when trace is missing or mostly invalid
    weak = _make_enf_trace(60, valid_frac=0.05)
    ev_weak = analyze_enf_stream(weak)
    assert ev_weak.applicable is False
    assert ev_weak.score is None

    # Classifier fit & predict
    clf = EnfStreamClassifier().fit([feats, feats], [0, 1])
    assert 0.0 <= clf.predict_score(feats) <= 1.0


def test_pillar2_hf_residual_stream():
    fs_hz = 16000
    sig = _make_speech_like_signal(fs_hz, 2.0) + 0.02 * np.sin(2 * np.pi * 5500 * np.arange(32000) / fs_hz)
    ev = analyze_hf_residual(sig, fs_hz)
    assert ev.applicable is True
    assert ev.score is not None and 0.0 <= ev.score <= 1.0
    assert "low_high_js_divergence" in ev.features

    # Low sample rate -> graceful abstention
    ev_low_fs = analyze_hf_residual(np.zeros(8000), 8000.0)
    assert ev_low_fs.applicable is False
    assert ev_low_fs.abstention_reason is not None


def test_pillar3_ssl_stream():
    fs_hz = 16000
    sig = _make_speech_like_signal(fs_hz, 2.0)
    ev = analyze_ssl_stream(sig, fs_hz)
    assert ev.applicable is True
    assert ev.score is not None and 0.0 <= ev.score <= 1.0

    feats = extract_spectrotemporal_features(sig, fs_hz)
    clf = SslStreamClassifier().fit([feats, feats], [0, 1])
    assert 0.0 <= clf.predict_score(feats) <= 1.0


def test_pillar4_prosodic_stream():
    fs_hz = 16000
    speech = _make_speech_like_signal(fs_hz, 2.5)
    ev_speech = analyze_prosodic_stream(speech, fs_hz)
    assert ev_speech.applicable is True
    assert ev_speech.weight_hint == 0.5
    assert ev_speech.score is not None and 0.0 <= ev_speech.score <= 1.0
    assert np.isfinite(ev_speech.features["jitter_local"])
    assert np.isfinite(ev_speech.features["hnr_db"])

    # Pure white noise -> non-speech abstention
    noise = np.random.default_rng(11).normal(0.0, 0.1, size=fs_hz * 2)
    ev_noise = analyze_prosodic_stream(noise, fs_hz)
    assert ev_noise.applicable is False
    assert ev_noise.score is None


def test_fusion_inconclusive_on_conflict_and_meta_learner():
    fusion = HybridEvidenceFusion()
    conflicting = [
        StreamEvidence("enf", True, 0.05, 0.9, 1.0),
        StreamEvidence("hf_residual", True, 0.95, 0.9, 1.0),
    ]
    res = fusion.fuse(conflicting)
    assert res.assessment == "INCONCLUSIVE"
    assert len(res.inconclusive_reasons) >= 1

    agreeing = [
        StreamEvidence("enf", True, 0.15, 0.85, 1.0),
        StreamEvidence("hf_residual", True, 0.20, 0.85, 1.0),
        StreamEvidence("ssl_speech", True, 0.18, 0.80, 1.0),
    ]
    res_ok = fusion.fuse(agreeing)
    assert res_ok.assessment == "LOW_SYNTHETIC_RISK"
    assert res_ok.fused_score is not None and res_ok.fused_score < 0.45

    # Meta-learner fit
    fusion.fit([agreeing, conflicting], [0, 1])
    res_ml = fusion.fuse(agreeing)
    assert res_ml.fused_score is not None


def test_hybrid_service_and_api_endpoint():
    fs_hz = 16000
    sig = _make_speech_like_signal(fs_hz, 2.5)
    fused = _make_enf_trace(10)
    res = run_hybrid_detection(sig, fs_hz, fused_trace=fused, reference_available=True, evidence_id="ev-1")
    assert res.evidence_id == "ev-1"
    assert len(res.streams) == 4
    assert res.advisory_only is True
    assert res.model_dump()["assessment"] in {
        "LOW_SYNTHETIC_RISK",
        "ELEVATED_SYNTHETIC_RISK",
        "HIGH_SYNTHETIC_RISK",
        "INCONCLUSIVE",
    }

    from fastapi import FastAPI
    from app.api.ml_routes import router as ml_router

    test_app = FastAPI()
    test_app.include_router(ml_router)

    buf = io.BytesIO()
    pcm16 = (np.clip(sig, -1.0, 1.0) * 32767.0).astype(np.int16)
    wavfile.write(buf, fs_hz, pcm16)
    buf.seek(0)
    client = TestClient(test_app)
    resp = client.post("/api/science/hybrid-analyze", files={"file": ("sample.wav", buf.read(), "audio/wav")})
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["streams"]) == 4
    assert body["assessment"] in {
        "LOW_SYNTHETIC_RISK",
        "ELEVATED_SYNTHETIC_RISK",
        "HIGH_SYNTHETIC_RISK",
        "INCONCLUSIVE",
    }
