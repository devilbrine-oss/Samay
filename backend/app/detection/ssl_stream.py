"""Pillar 3: Lightweight speech representation & spoof-artifact stream.

Provides a 100% offline, CPU-fast spectro-temporal representation (log-mel
filterbank + delta/delta-delta modulation + sub-band temporal variance) paired
with a lightweight logistic classifier, plus an optional local ONNX hook for
truncated SSL backbones (e.g., Wav2Vec2 / XLSR / HuBERT / WavLM) when
``onnxruntime`` and a local ``.onnx`` model file are available.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional, Sequence

import numpy as np
from scipy.signal import stft
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from app.detection.stream_types import StreamEvidence

logger = logging.getLogger(__name__)

_MIN_DURATION_S = 0.5
_N_MELS = 24


def _hz_to_mel(hz: np.ndarray | float) -> np.ndarray | float:
    return 2595.0 * np.log10(1.0 + np.asarray(hz) / 700.0)


def _mel_to_hz(mel: np.ndarray | float) -> np.ndarray | float:
    return 700.0 * (10.0 ** (np.asarray(mel) / 2595.0) - 1.0)


def _mel_filterbank(n_fft: int, fs_hz: float, n_mels: int = _N_MELS) -> np.ndarray:
    n_freqs = n_fft // 2 + 1
    fft_freqs = np.linspace(0.0, fs_hz / 2.0, n_freqs)
    mel_pts = np.linspace(_hz_to_mel(50.0), _hz_to_mel(fs_hz / 2.0), n_mels + 2)
    hz_pts = _mel_to_hz(mel_pts)

    fb = np.zeros((n_mels, n_freqs), dtype=np.float64)
    for m in range(1, n_mels + 1):
        left, center, right = hz_pts[m - 1], hz_pts[m], hz_pts[m + 1]
        up = (fft_freqs - left) / max(center - left, 1e-9)
        down = (right - fft_freqs) / max(right - center, 1e-9)
        fb[m - 1] = np.maximum(0.0, np.minimum(up, down))
    return fb


def extract_spectrotemporal_features(samples: np.ndarray, fs_hz: float) -> dict[str, float]:
    """Extract compact spectro-temporal & modulation spoof-artifact features."""
    x = np.asarray(samples, dtype=np.float64)
    if x.ndim > 1:
        x = np.mean(x, axis=1)

    nperseg = min(512, max(128, int(0.025 * fs_hz)))
    noverlap = nperseg // 2
    _, _, Z = stft(x, fs=fs_hz, nperseg=nperseg, noverlap=noverlap)
    power = np.abs(Z) ** 2

    fb = _mel_filterbank(nperseg, fs_hz, n_mels=_N_MELS)
    mel_spec = np.log1p(fb @ power + 1e-12)  # shape (n_mels, n_frames)

    if mel_spec.shape[1] < 3:
        return {
            "ssl_mel_var_mean": 0.0,
            "ssl_delta_energy": 0.0,
            "ssl_delta2_energy": 0.0,
            "ssl_subband_corr_mean": 0.0,
            "ssl_temporal_smoothness": 0.0,
            "ssl_spectral_contrast": 0.0,
        }

    delta1 = np.diff(mel_spec, axis=1)
    delta2 = np.diff(delta1, axis=1)

    mel_var_mean = float(np.mean(np.var(mel_spec, axis=1)))
    delta_energy = float(np.mean(delta1 ** 2))
    delta2_energy = float(np.mean(delta2 ** 2))

    # Adjacent mel-band correlation (neural vocoders often over-smooth across bands)
    corrs: list[float] = []
    for i in range(mel_spec.shape[0] - 1):
        a, b = mel_spec[i], mel_spec[i + 1]
        if np.std(a) > 1e-9 and np.std(b) > 1e-9:
            c = float(np.corrcoef(a, b)[0, 1])
            if np.isfinite(c):
                corrs.append(c)
    subband_corr = float(np.mean(corrs)) if corrs else 0.0

    # Ratio of frame-to-frame delta energy to total variance (low => over-smoothed)
    temporal_smoothness = float(delta_energy / (mel_var_mean + 1e-9))
    spectral_contrast = float(np.mean(np.percentile(mel_spec, 90, axis=0) - np.percentile(mel_spec, 10, axis=0)))

    return {
        "ssl_mel_var_mean": mel_var_mean,
        "ssl_delta_energy": delta_energy,
        "ssl_delta2_energy": delta2_energy,
        "ssl_subband_corr_mean": subband_corr,
        "ssl_temporal_smoothness": temporal_smoothness,
        "ssl_spectral_contrast": spectral_contrast,
    }


SSL_FEATURE_NAMES: list[str] = [
    "ssl_mel_var_mean",
    "ssl_delta_energy",
    "ssl_delta2_energy",
    "ssl_subband_corr_mean",
    "ssl_temporal_smoothness",
    "ssl_spectral_contrast",
]


class SslStreamClassifier:
    """Lightweight logistic classifier over spectro-temporal / SSL features."""

    def __init__(self) -> None:
        self.pipeline = Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
            ("clf", LogisticRegression(max_iter=1000, C=1.0)),
        ])
        self.is_fitted = False

    def fit(self, feature_dicts: Sequence[dict[str, float]], labels: Sequence[int]) -> "SslStreamClassifier":
        X = np.asarray([[d.get(k, np.nan) for k in SSL_FEATURE_NAMES] for d in feature_dicts], dtype=np.float64)
        y = np.asarray(labels, dtype=int)
        self.pipeline.fit(X, y)
        self.is_fitted = True
        return self

    def predict_score(self, features: dict[str, float]) -> float:
        if not self.is_fitted:
            return _heuristic_ssl_score(features)
        X = np.asarray([[features.get(k, np.nan) for k in SSL_FEATURE_NAMES]], dtype=np.float64)
        return float(np.clip(self.pipeline.predict_proba(X)[0, 1], 0.0, 1.0))


def _heuristic_ssl_score(features: dict[str, float]) -> float:
    """Fallback artifact score when no trained SSL/logistic head is loaded."""
    corr = features.get("ssl_subband_corr_mean", 0.5)
    smooth = features.get("ssl_temporal_smoothness", 0.3)
    contrast = features.get("ssl_spectral_contrast", 2.0)

    # Very high adjacent-band correlation + low temporal modulation smoothness => vocoder smoothing
    corr_risk = float(np.clip((corr - 0.70) / 0.28, 0.0, 1.0)) * 0.45
    smooth_risk = float(np.clip(1.0 - smooth / 0.40, 0.0, 1.0)) * 0.35
    contrast_risk = float(np.clip(1.0 - contrast / 4.0, 0.0, 1.0)) * 0.20
    return float(np.clip(corr_risk + smooth_risk + contrast_risk, 0.0, 1.0))


def _try_onnx_ssl_score(samples: np.ndarray, onnx_model_path: Optional[Path]) -> Optional[float]:
    """Optional local ONNX SSL backbone hook (never downloads; CPU-only)."""
    if onnx_model_path is None or not Path(onnx_model_path).is_file():
        return None
    try:
        import onnxruntime as ort  # type: ignore[import-not-found]
    except ImportError:
        return None
    try:
        sess = ort.InferenceSession(str(onnx_model_path), providers=["CPUExecutionProvider"])
        input_name = sess.get_inputs()[0].name
        wav = np.asarray(samples, dtype=np.float32).reshape(1, -1)
        outputs = sess.run(None, {input_name: wav})
        logits = np.asarray(outputs[0], dtype=np.float64).ravel()
        if logits.size == 1:
            return float(1.0 / (1.0 + np.exp(-logits[0])))
        exp_l = np.exp(logits - np.max(logits))
        probs = exp_l / np.sum(exp_l)
        return float(np.clip(probs[-1], 0.0, 1.0))
    except Exception:  # noqa: BLE001
        logger.warning("ONNX SSL inference failed; falling back to spectro-temporal stream", exc_info=True)
        return None


def analyze_ssl_stream(
    samples: np.ndarray,
    fs_hz: float,
    *,
    classifier: Optional[SslStreamClassifier] = None,
    onnx_model_path: Optional[Path] = None,
) -> StreamEvidence:
    """Run Pillar 3 lightweight speech representation stream."""
    x = np.asarray(samples, dtype=np.float64)
    if x.ndim > 1:
        x = np.mean(x, axis=1)

    duration_s = len(x) / fs_hz if fs_hz > 0 else 0.0
    if duration_s < _MIN_DURATION_S or float(np.sqrt(np.mean(x ** 2))) < 1e-6:
        return StreamEvidence(
            stream_name="ssl_speech",
            applicable=False,
            score=None,
            confidence=0.0,
            weight_hint=1.0,
            abstention_reason="Audio too short or silent for spectro-temporal representation.",
        )

    feats = extract_spectrotemporal_features(x, fs_hz)
    onnx_score = _try_onnx_ssl_score(x, onnx_model_path)
    if onnx_score is not None:
        score = onnx_score
        backend_note = "Local ONNX SSL backbone"
        conf = float(np.clip(0.70 + 0.25 * min(duration_s / 4.0, 1.0), 0.3, 0.95))
    else:
        score = classifier.predict_score(feats) if classifier is not None else _heuristic_ssl_score(feats)
        backend_note = "CPU spectro-temporal representation"
        conf = float(np.clip(0.55 + 0.30 * min(duration_s / 4.0, 1.0), 0.2, 0.85))

    explanations = [
        f"{backend_note}: sub-band correlation={feats['ssl_subband_corr_mean']:.3f}, "
        f"temporal smoothness={feats['ssl_temporal_smoothness']:.3f}."
    ]
    return StreamEvidence(
        stream_name="ssl_speech",
        applicable=True,
        score=score,
        confidence=conf,
        weight_hint=1.0,
        features=feats,
        explanations=explanations,
    )
