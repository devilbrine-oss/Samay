"""Pillar 4: Biological & prosodic speech stream.

Extracts vocal-fold biomechanical and formant-dynamics features for speech
recordings:
- Local jitter (cycle-to-cycle pitch period perturbation)
- Local shimmer (cycle-to-cycle peak amplitude perturbation)
- Harmonics-to-Noise Ratio (HNR, dB)
- MFCC summary & delta variance + spectral bandwidth & spectral tilt

Because modern TTS systems increasingly approximate these cues, this stream
carries a conservative ``weight_hint=0.5`` and abstains on non-speech audio.
"""
from __future__ import annotations

import numpy as np
from scipy.fftpack import dct
from scipy.signal import stft

from app.detection.stream_types import StreamEvidence

_MIN_DURATION_S = 0.5
_F0_MIN_HZ = 65.0
_F0_MAX_HZ = 380.0
_MIN_VOICED_FRAMES = 5
_MIN_VOICED_FRACTION = 0.12


def _estimate_frame_f0_hnr(
    frame: np.ndarray,
    fs_hz: float,
) -> tuple[Optional[float], Optional[float], float]:
    """Autocorrelation-based F0, HNR (dB), and peak amplitude for one frame."""
    rms = float(np.sqrt(np.mean(frame ** 2)))
    if rms < 1e-4:
        return None, None, 0.0

    centered = frame - np.mean(frame)
    acf = np.correlate(centered, centered, mode="full")[len(centered) - 1 :]
    if acf[0] <= 1e-12:
        return None, None, float(np.max(np.abs(centered)))

    acf_norm = acf / acf[0]
    lag_min = max(2, int(fs_hz / _F0_MAX_HZ))
    lag_max = min(len(acf_norm) - 1, int(fs_hz / _F0_MIN_HZ))
    if lag_max <= lag_min:
        return None, None, float(np.max(np.abs(centered)))

    segment = acf_norm[lag_min : lag_max + 1]
    best_idx = int(np.argmax(segment))
    r_max = float(segment[best_idx])
    if r_max < 0.35:
        return None, None, float(np.max(np.abs(centered)))

    lag = lag_min + best_idx
    f0 = float(fs_hz / lag)
    r_clamped = float(np.clip(r_max, 1e-6, 0.9999))
    hnr_db = float(10.0 * np.log10(r_clamped / (1.0 - r_clamped)))
    peak_amp = float(np.max(np.abs(centered)))
    return f0, hnr_db, peak_amp


def extract_prosodic_features(samples: np.ndarray, fs_hz: float) -> dict[str, float]:
    """Extract jitter, shimmer, HNR, MFCC, spectral bandwidth & tilt."""
    x = np.asarray(samples, dtype=np.float64)
    if x.ndim > 1:
        x = np.mean(x, axis=1)

    frame_len = max(128, int(0.030 * fs_hz))
    hop_len = max(64, int(0.010 * fs_hz))
    n_frames = max(0, (len(x) - frame_len) // hop_len + 1)

    f0_list: list[float] = []
    hnr_list: list[float] = []
    amp_list: list[float] = []
    for i in range(n_frames):
        start = i * hop_len
        frame = x[start : start + frame_len]
        f0, hnr, amp = _estimate_frame_f0_hnr(frame, fs_hz)
        if f0 is not None and hnr is not None:
            f0_list.append(f0)
            hnr_list.append(hnr)
            amp_list.append(amp)

    voiced_fraction = float(len(f0_list) / max(n_frames, 1))
    if len(f0_list) < _MIN_VOICED_FRAMES:
        return {
            "voiced_fraction": voiced_fraction,
            "n_voiced_frames": float(len(f0_list)),
            "jitter_local": float("nan"),
            "shimmer_local": float("nan"),
            "hnr_db": float("nan"),
            "f0_mean_hz": float("nan"),
            "f0_std_hz": float("nan"),
            "spectral_bandwidth_hz": float("nan"),
            "spectral_tilt": float("nan"),
            "mfcc_delta_var": float("nan"),
        }

    periods = 1.0 / np.asarray(f0_list, dtype=np.float64)
    amps = np.asarray(amp_list, dtype=np.float64)

    jitter_local = float(np.mean(np.abs(np.diff(periods))) / (np.mean(periods) + 1e-12))
    shimmer_local = float(np.mean(np.abs(np.diff(amps))) / (np.mean(amps) + 1e-12))
    hnr_db = float(np.median(hnr_list))
    f0_mean_hz = float(np.mean(f0_list))
    f0_std_hz = float(np.std(f0_list))

    # Spectral bandwidth, tilt, and MFCC delta variance
    nperseg = min(512, frame_len)
    _, _, Z = stft(x, fs=fs_hz, nperseg=nperseg, noverlap=nperseg // 2)
    mag = np.abs(Z) + 1e-12
    freqs = np.linspace(0.0, fs_hz / 2.0, mag.shape[0])
    mag_sum = np.sum(mag, axis=0, keepdims=True) + 1e-12
    probs = mag / mag_sum
    centroid = np.sum(freqs[:, None] * probs, axis=0)
    bw = np.sqrt(np.sum(((freqs[:, None] - centroid[None, :]) ** 2) * probs, axis=0))
    spectral_bandwidth_hz = float(np.median(bw))

    # Spectral tilt via log-magnitude slope across frequency
    mean_log_mag = np.mean(np.log(mag), axis=1)
    if len(freqs) > 2:
        tilt = float(np.polyfit(freqs / max(freqs[-1], 1.0), mean_log_mag, 1)[0])
    else:
        tilt = 0.0

    # Compact 13-dim MFCC via DCT of log-power spectrum
    log_pow = np.log(mag ** 2 + 1e-12)
    mfcc = dct(log_pow, type=2, axis=0, norm="ortho")[:13, :]
    if mfcc.shape[1] > 1:
        mfcc_delta_var = float(np.mean(np.var(np.diff(mfcc, axis=1), axis=1)))
    else:
        mfcc_delta_var = 0.0

    return {
        "voiced_fraction": voiced_fraction,
        "n_voiced_frames": float(len(f0_list)),
        "jitter_local": jitter_local,
        "shimmer_local": shimmer_local,
        "hnr_db": hnr_db,
        "f0_mean_hz": f0_mean_hz,
        "f0_std_hz": f0_std_hz,
        "spectral_bandwidth_hz": spectral_bandwidth_hz,
        "spectral_tilt": tilt,
        "mfcc_delta_var": mfcc_delta_var,
    }


def analyze_prosodic_stream(samples: np.ndarray, fs_hz: float) -> StreamEvidence:
    """Run Pillar 4 biological & prosodic speech authenticity analysis."""
    x = np.asarray(samples, dtype=np.float64)
    if x.ndim > 1:
        x = np.mean(x, axis=1)

    duration_s = len(x) / fs_hz if fs_hz > 0 else 0.0
    if duration_s < _MIN_DURATION_S or float(np.sqrt(np.mean(x ** 2))) < 1e-6:
        return StreamEvidence(
            stream_name="prosodic",
            applicable=False,
            score=None,
            confidence=0.0,
            weight_hint=0.5,
            abstention_reason="Audio too short or silent for prosodic analysis.",
        )

    feats = extract_prosodic_features(x, fs_hz)
    voiced_frac = feats["voiced_fraction"]
    n_voiced = feats["n_voiced_frames"]

    if n_voiced < _MIN_VOICED_FRAMES or voiced_frac < _MIN_VOICED_FRACTION:
        return StreamEvidence(
            stream_name="prosodic",
            applicable=False,
            score=None,
            confidence=0.0,
            weight_hint=0.5,
            abstention_reason="Insufficient voiced speech frames; treating as non-speech.",
            features=feats,
            explanations=["Non-speech or unvoiced audio: biological/prosodic stream abstained."],
        )

    jitter = feats["jitter_local"]
    shimmer = feats["shimmer_local"]
    hnr = feats["hnr_db"]
    f0_std = feats["f0_std_hz"]

    # Synthetic speech often exhibits overly smooth pitch/amplitude (very low jitter/shimmer
    # or unnaturally high HNR / flat F0 contour).
    jitter_risk = float(np.clip(1.0 - jitter / 0.015, 0.0, 1.0)) * 0.35
    shimmer_risk = float(np.clip(1.0 - shimmer / 0.06, 0.0, 1.0)) * 0.30
    hnr_risk = float(np.clip((hnr - 12.0) / 18.0, 0.0, 1.0)) * 0.20
    f0_flat_risk = float(np.clip(1.0 - f0_std / 20.0, 0.0, 1.0)) * 0.15

    score = float(np.clip(jitter_risk + shimmer_risk + hnr_risk + f0_flat_risk, 0.0, 1.0))
    conf = float(np.clip(0.35 + 0.45 * min(voiced_frac / 0.6, 1.0), 0.15, 0.75))

    explanations = [
        f"Voiced fraction={voiced_frac:.2f}, jitter={jitter:.4f}, shimmer={shimmer:.4f}, HNR={hnr:.1f} dB.",
        "Prosodic cues carry conservative weight (0.5) as modern TTS can approximate vocal-fold statistics.",
    ]
    return StreamEvidence(
        stream_name="prosodic",
        applicable=True,
        score=score,
        confidence=conf,
        weight_hint=0.5,
        features=feats,
        explanations=explanations,
    )
