"""Pillar 2: High-frequency residual stream (anti-spectral-bias detector).

Inspired by SONAR (Spectral-cONtrastive Audio Residuals), this module
separates the low-frequency semantic band from the high-frequency residual
band (> 4 kHz) and measures high-band spectral flatness, flux, phase
discontinuity, kurtosis, and low-vs-high Jensen-Shannon divergence.
"""
from __future__ import annotations

import numpy as np
from scipy.signal import butter, sosfiltfilt, stft
from scipy.spatial.distance import jensenshannon
from scipy.stats import kurtosis

from app.detection.stream_types import StreamEvidence

_MIN_SAMPLE_RATE_HZ = 12000.0
_MIN_DURATION_S = 0.5
_SPLIT_FREQ_HZ = 4000.0


def extract_hf_residual_features(samples: np.ndarray, fs_hz: float) -> dict[str, float]:
    """Extract high-frequency residual and low-vs-high divergence features."""
    x = np.asarray(samples, dtype=np.float64)
    if x.ndim > 1:
        x = np.mean(x, axis=1)

    nyquist = fs_hz * 0.5
    cutoff = min(_SPLIT_FREQ_HZ, nyquist * 0.8)

    sos_hp = butter(6, cutoff / nyquist, btype="highpass", output="sos")
    sos_lp = butter(6, cutoff / nyquist, btype="lowpass", output="sos")
    hf = sosfiltfilt(sos_hp, x)
    lf = sosfiltfilt(sos_lp, x)

    total_energy = float(np.mean(x ** 2)) + 1e-18
    hf_energy = float(np.mean(hf ** 2))
    lf_energy = float(np.mean(lf ** 2)) + 1e-18
    hf_energy_ratio = float(hf_energy / total_energy)
    hf_lf_ratio = float(hf_energy / lf_energy)

    nperseg = min(512, max(64, len(hf) // 8))
    _, _, Z_hf = stft(hf, fs=fs_hz, nperseg=nperseg, noverlap=nperseg // 2)
    _, _, Z_lf = stft(lf, fs=fs_hz, nperseg=nperseg, noverlap=nperseg // 2)

    mag_hf = np.abs(Z_hf) + 1e-12
    mag_lf = np.abs(Z_lf) + 1e-12
    power_hf = mag_hf ** 2

    # Spectral flatness in the high band
    geo_mean = np.exp(np.mean(np.log(power_hf), axis=0))
    arith_mean = np.mean(power_hf, axis=0) + 1e-18
    hf_spectral_flatness = float(np.median(geo_mean / arith_mean))

    # Spectral flux across frames in the high band
    if mag_hf.shape[1] > 1:
        norm_mag = mag_hf / (np.sum(mag_hf, axis=0, keepdims=True) + 1e-12)
        flux = np.sqrt(np.sum(np.diff(norm_mag, axis=1) ** 2, axis=0))
        hf_spectral_flux = float(np.mean(flux))
    else:
        hf_spectral_flux = 0.0

    # Phase derivative irregularity in high band
    phase_hf = np.unwrap(np.angle(Z_hf), axis=1)
    if phase_hf.shape[1] > 2:
        phase_d2 = np.diff(phase_hf, n=2, axis=1)
        hf_phase_diff_std = float(np.std(phase_d2))
    else:
        hf_phase_diff_std = 0.0

    # Jensen-Shannon divergence between normalized LF and HF spectral envelopes (resampled to 32 bins)
    env_lf = np.mean(mag_lf, axis=1)
    env_hf = np.mean(mag_hf, axis=1)
    bins = 32
    p_lf = np.interp(np.linspace(0, 1, bins), np.linspace(0, 1, len(env_lf)), env_lf)
    p_hf = np.interp(np.linspace(0, 1, bins), np.linspace(0, 1, len(env_hf)), env_hf)
    p_lf = np.maximum(p_lf, 1e-12)
    p_hf = np.maximum(p_hf, 1e-12)
    p_lf /= np.sum(p_lf)
    p_hf /= np.sum(p_hf)
    js_div = float(jensenshannon(p_lf, p_hf, base=2.0) ** 2)

    hf_kurt = float(kurtosis(hf, bias=False)) if len(hf) >= 16 else 0.0

    return {
        "hf_energy_ratio": hf_energy_ratio,
        "hf_lf_ratio": hf_lf_ratio,
        "hf_spectral_flatness": hf_spectral_flatness,
        "hf_spectral_flux": hf_spectral_flux,
        "hf_phase_diff_std": hf_phase_diff_std,
        "low_high_js_divergence": js_div,
        "hf_kurtosis": hf_kurt,
    }


def analyze_hf_residual(samples: np.ndarray, fs_hz: float) -> StreamEvidence:
    """Run Pillar 2 high-frequency residual analysis on raw audio samples."""
    x = np.asarray(samples, dtype=np.float64)
    if x.ndim > 1:
        x = np.mean(x, axis=1)

    duration_s = len(x) / fs_hz if fs_hz > 0 else 0.0
    if fs_hz < _MIN_SAMPLE_RATE_HZ:
        return StreamEvidence(
            stream_name="hf_residual",
            applicable=False,
            score=None,
            confidence=0.0,
            weight_hint=1.0,
            abstention_reason=f"Sample rate {fs_hz:.0f} Hz < {_MIN_SAMPLE_RATE_HZ:.0f} Hz; high-frequency band unavailable.",
        )
    if duration_s < _MIN_DURATION_S or float(np.sqrt(np.mean(x ** 2))) < 1e-6:
        return StreamEvidence(
            stream_name="hf_residual",
            applicable=False,
            score=None,
            confidence=0.0,
            weight_hint=1.0,
            abstention_reason="Audio too short or silent for high-frequency residual analysis.",
        )

    feats = extract_hf_residual_features(x, fs_hz)

    # Combine anti-spectral-bias indicators:
    # - Synthetic vocoders often produce either an unnaturally flat/noisy HF band or
    #   a sharp spectral cutoff (very low HF energy ratio + high JS divergence).
    hf_ratio = feats["hf_energy_ratio"]
    flatness = feats["hf_spectral_flatness"]
    js_div = feats["low_high_js_divergence"]

    cutoff_risk = float(np.clip(1.0 - (hf_ratio / 0.02), 0.0, 1.0)) * 0.45
    flatness_risk = float(np.clip((flatness - 0.15) / 0.65, 0.0, 1.0)) * 0.30
    js_risk = float(np.clip(js_div / 0.5, 0.0, 1.0)) * 0.25
    score = float(np.clip(cutoff_risk + flatness_risk + js_risk, 0.0, 1.0))

    conf = float(np.clip(0.55 + 0.35 * min(duration_s / 5.0, 1.0), 0.2, 0.90))
    explanations = [
        f"HF (>4 kHz) energy ratio={hf_ratio:.5f}, spectral flatness={flatness:.3f}.",
        f"Low-vs-high band JS divergence={js_div:.3f}.",
    ]
    return StreamEvidence(
        stream_name="hf_residual",
        applicable=True,
        score=score,
        confidence=conf,
        weight_hint=1.0,
        features=feats,
        explanations=explanations,
    )
