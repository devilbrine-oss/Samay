"""Pillar 1: Rich ENF learned-representation features & classifier.

Upgrades SAMAY's ENF stream from a simple presence/threshold check to a
27-feature distributional, derivative, spectral, and phase-continuity /
harmonic-coherence representation (inspired by IEEE 2025 ENF-XGBoost,
ENFCL/MSENFformer, and MFIN).
"""
from __future__ import annotations

import logging
from typing import Any, Optional, Sequence

import numpy as np
from scipy.signal import hilbert
from scipy.stats import kurtosis, skew
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from app.detection.stream_types import StreamEvidence
from app.dsp.types import FrequencyTrace

logger = logging.getLogger(__name__)

ENF_STREAM_FEATURE_NAMES: list[str] = [
    # Distributional (including 25th percentile and IQR highlighted in 2025 IEEE study)
    "enf_p10_hz",
    "enf_p25_hz",
    "enf_median_hz",
    "enf_p75_hz",
    "enf_p90_hz",
    "enf_iqr_mhz",
    "enf_std_mhz",
    "enf_mad_mhz",
    "enf_skew",
    "enf_kurtosis",
    # 1st & 2nd order derivatives (rate of change)
    "enf_df_abs_median_mhz_s",
    "enf_df_abs_p95_mhz_s",
    "enf_df_std_mhz_s",
    "enf_d2f_abs_median_mhz_s2",
    "enf_d2f_std_mhz_s2",
    "enf_derivative_energy",
    # Spectral properties of the ENF trajectory
    "enf_spectral_centroid_hz",
    "enf_spectral_bandwidth_hz",
    "enf_spectral_flatness",
    "enf_spectral_rolloff_hz",
    "enf_zero_crossing_rate",
    # Phase continuity & multi-harmonic coherence (MFIN / ENFCL inspired)
    "enf_phase_zero_order_std_rad",
    "enf_phase_first_order_std_rad_s",
    "enf_phase_jump_fraction",
    "enf_harmonic_coherence_mean",
    "enf_harmonic_snr_mean_db",
    "enf_valid_fraction",
]


def _nan_feature_dict() -> dict[str, float]:
    return {name: float("nan") for name in ENF_STREAM_FEATURE_NAMES}


def _safe_float(val: Any) -> float:
    try:
        out = float(val)
        return out if np.isfinite(out) else float("nan")
    except (TypeError, ValueError):
        return float("nan")


def extract_enf_stream_features(
    fused_trace: Optional[FrequencyTrace],
    harmonic_traces: Optional[dict[int | str, FrequencyTrace]] = None,
) -> dict[str, float]:
    """Extract 27 statistical, derivative, spectral, and phase-coherence features."""
    feats = _nan_feature_dict()
    if fused_trace is None or len(fused_trace.freq_hz) == 0:
        return feats

    valid_mask = np.asarray(fused_trace.valid, dtype=bool)
    freqs_all = np.asarray(fused_trace.freq_hz, dtype=np.float64)
    valid_mask = valid_mask & np.isfinite(freqs_all)
    n_total = len(freqs_all)
    valid_frac = float(np.sum(valid_mask) / n_total) if n_total > 0 else 0.0
    feats["enf_valid_fraction"] = valid_frac

    vals = freqs_all[valid_mask]
    if vals.size < 4:
        return feats

    step_s = float(fused_trace.step_s) if fused_trace.step_s and fused_trace.step_s > 0 else 1.0

    # --- Distributional features ---
    p10, p25, med, p75, p90 = np.percentile(vals, [10, 25, 50, 75, 90])
    iqr_mhz = (p75 - p25) * 1000.0
    std_mhz = float(np.std(vals, ddof=1)) * 1000.0 if vals.size > 1 else 0.0
    mad_mhz = float(np.median(np.abs(vals - med))) * 1000.0

    feats["enf_p10_hz"] = float(p10)
    feats["enf_p25_hz"] = float(p25)
    feats["enf_median_hz"] = float(med)
    feats["enf_p75_hz"] = float(p75)
    feats["enf_p90_hz"] = float(p90)
    feats["enf_iqr_mhz"] = float(iqr_mhz)
    feats["enf_std_mhz"] = std_mhz
    feats["enf_mad_mhz"] = mad_mhz
    feats["enf_skew"] = _safe_float(skew(vals, bias=False)) if vals.size >= 4 else float("nan")
    feats["enf_kurtosis"] = _safe_float(kurtosis(vals, bias=False)) if vals.size >= 4 else float("nan")

    # --- Derivative features (interpolate gaps linearly for smooth diff) ---
    idx_all = np.arange(n_total, dtype=np.float64)
    interp_vals = np.interp(idx_all, idx_all[valid_mask], vals)
    df = np.diff(interp_vals) / step_s
    df_mhz = df * 1000.0
    feats["enf_df_abs_median_mhz_s"] = float(np.median(np.abs(df_mhz)))
    feats["enf_df_abs_p95_mhz_s"] = float(np.percentile(np.abs(df_mhz), 95))
    feats["enf_df_std_mhz_s"] = float(np.std(df_mhz, ddof=1)) if df_mhz.size > 1 else 0.0
    feats["enf_derivative_energy"] = float(np.mean(df_mhz ** 2))

    if df_mhz.size >= 2:
        d2f_mhz = np.diff(df_mhz) / step_s
        feats["enf_d2f_abs_median_mhz_s2"] = float(np.median(np.abs(d2f_mhz)))
        feats["enf_d2f_std_mhz_s2"] = float(np.std(d2f_mhz, ddof=1)) if d2f_mhz.size > 1 else 0.0

    # --- Spectral features of the centered ENF trajectory ---
    centered = interp_vals - np.mean(interp_vals)
    zcr = float(np.mean(np.diff(np.signbit(centered)).astype(np.float64))) if centered.size > 1 else 0.0
    feats["enf_zero_crossing_rate"] = zcr

    n_fft = max(8, len(centered))
    mag = np.abs(np.fft.rfft(centered, n=n_fft))
    freqs_fft = np.fft.rfftfreq(n_fft, d=step_s)
    # Exclude DC bin (index 0)
    if mag.size > 1:
        mag_ac = mag[1:]
        f_ac = freqs_fft[1:]
        mag_sum = float(np.sum(mag_ac))
        if mag_sum > 1e-12:
            probs = mag_ac / mag_sum
            centroid = float(np.sum(f_ac * probs))
            bandwidth = float(np.sqrt(np.sum(((f_ac - centroid) ** 2) * probs)))
            cum = np.cumsum(probs)
            rolloff_idx = int(np.searchsorted(cum, 0.85))
            rolloff_idx = min(rolloff_idx, len(f_ac) - 1)
            rolloff = float(f_ac[rolloff_idx])
            power = mag_ac ** 2 + 1e-18
            geo_mean = float(np.exp(np.mean(np.log(power))))
            arith_mean = float(np.mean(power))
            flatness = float(geo_mean / arith_mean) if arith_mean > 0 else 0.0

            feats["enf_spectral_centroid_hz"] = centroid
            feats["enf_spectral_bandwidth_hz"] = bandwidth
            feats["enf_spectral_flatness"] = flatness
            feats["enf_spectral_rolloff_hz"] = rolloff

    # --- Phase continuity (zero-order & first-order phase via analytic signal) ---
    analytic = hilbert(centered)
    inst_phase = np.unwrap(np.angle(analytic))
    phase_diff = np.diff(inst_phase) / step_s
    phase_residual = np.diff(phase_diff) if phase_diff.size >= 2 else np.array([0.0])

    feats["enf_phase_zero_order_std_rad"] = float(np.std(inst_phase - np.polyval(np.polyfit(idx_all, inst_phase, 1), idx_all)))
    feats["enf_phase_first_order_std_rad_s"] = float(np.std(phase_diff)) if phase_diff.size > 0 else 0.0
    if phase_residual.size > 0:
        mad_pr = float(np.median(np.abs(phase_residual - np.median(phase_residual)))) + 1e-9
        jump_frac = float(np.mean(np.abs(phase_residual) > 4.0 * mad_pr))
        feats["enf_phase_jump_fraction"] = jump_frac

    # --- Multi-harmonic coherence & SNR ---
    if harmonic_traces:
        snrs: list[float] = []
        corrs: list[float] = []
        trace_list = [t for t in harmonic_traces.values() if t is not None and len(t.freq_hz) == n_total]
        for tr in trace_list:
            if tr.snr_db is not None:
                snr_arr = np.asarray(tr.snr_db, dtype=np.float64)
                snr_valid = snr_arr[np.asarray(tr.valid, dtype=bool) & np.isfinite(snr_arr)]
                if snr_valid.size > 0:
                    snrs.append(float(np.median(snr_valid)))
        for i in range(len(trace_list)):
            for j in range(i + 1, len(trace_list)):
                ti, tj = trace_list[i], trace_list[j]
                both = np.asarray(ti.valid, dtype=bool) & np.asarray(tj.valid, dtype=bool)
                fi = np.asarray(ti.freq_hz, dtype=np.float64)[both]
                fj = np.asarray(tj.freq_hz, dtype=np.float64)[both]
                if fi.size >= 4 and np.std(fi) > 1e-9 and np.std(fj) > 1e-9:
                    c = float(np.corrcoef(fi, fj)[0, 1])
                    if np.isfinite(c):
                        corrs.append(c)
        if snrs:
            feats["enf_harmonic_snr_mean_db"] = float(np.mean(snrs))
        if corrs:
            feats["enf_harmonic_coherence_mean"] = float(np.mean(corrs))

    return feats


class EnfStreamClassifier:
    """Calibrated sklearn pipeline for Pillar 1 ENF anomaly/synthetic scoring."""

    def __init__(self) -> None:
        self.pipeline = Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
            ("clf", LogisticRegression(max_iter=1000, C=1.0)),
        ])
        self.is_fitted = False

    def fit(self, feature_dicts: Sequence[dict[str, float]], labels: Sequence[int]) -> "EnfStreamClassifier":
        X = np.asarray([[d.get(k, np.nan) for k in ENF_STREAM_FEATURE_NAMES] for d in feature_dicts], dtype=np.float64)
        y = np.asarray(labels, dtype=int)
        self.pipeline.fit(X, y)
        self.is_fitted = True
        return self

    def predict_score(self, features: dict[str, float]) -> float:
        if not self.is_fitted:
            return _heuristic_enf_score(features)
        X = np.asarray([[features.get(k, np.nan) for k in ENF_STREAM_FEATURE_NAMES]], dtype=np.float64)
        proba = self.pipeline.predict_proba(X)[0, 1]
        return float(np.clip(proba, 0.0, 1.0))


def _heuristic_enf_score(features: dict[str, float]) -> float:
    """Physics-grounded fallback score when no trained EnfStreamClassifier is loaded.

    Evaluates:
    - Implausibly flat/zero-variance ENF (synthetic silence or constant tone)
    - Excessive derivative energy / phase jumps (spliced or poorly synthesized trace)
    - Weak harmonic coherence across multiples of 50 Hz
    """
    iqr = features.get("enf_iqr_mhz", float("nan"))
    jump_frac = features.get("enf_phase_jump_fraction", float("nan"))
    coh = features.get("enf_harmonic_coherence_mean", float("nan"))
    bw = features.get("enf_spectral_bandwidth_hz", float("nan"))

    risk_terms: list[float] = []
    if np.isfinite(iqr):
        # Real grid ENF wander typically has IQR ~ 5–80 mHz; near-zero or huge IQR is suspicious
        if iqr < 1.5:
            risk_terms.append(0.75)
        elif iqr > 150.0:
            risk_terms.append(0.70)
        else:
            risk_terms.append(0.20)
    if np.isfinite(jump_frac):
        risk_terms.append(float(np.clip(jump_frac * 2.5, 0.05, 0.95)))
    if np.isfinite(coh):
        # High positive correlation between harmonics supports genuine physical coupling
        risk_terms.append(float(np.clip(0.5 * (1.0 - coh), 0.05, 0.90)))
    if np.isfinite(bw):
        # Very high spectral bandwidth in ENF wander indicates noise/artifact
        risk_terms.append(float(np.clip(bw * 1.5, 0.10, 0.85)))

    if not risk_terms:
        return 0.5
    return float(np.clip(np.mean(risk_terms), 0.0, 1.0))


def analyze_enf_stream(
    fused_trace: Optional[FrequencyTrace],
    harmonic_traces: Optional[dict[int | str, FrequencyTrace]] = None,
    *,
    classifier: Optional[EnfStreamClassifier] = None,
    reference_available: bool = True,
) -> StreamEvidence:
    """Run Pillar 1 ENF analysis and return normalized ``StreamEvidence``."""
    feats = extract_enf_stream_features(fused_trace, harmonic_traces)
    valid_frac = feats.get("enf_valid_fraction", 0.0)

    if fused_trace is None or not np.isfinite(valid_frac) or valid_frac < 0.15:
        return StreamEvidence(
            stream_name="enf",
            applicable=False,
            score=None,
            confidence=0.0,
            weight_hint=1.0,
            abstention_reason="Insufficient valid ENF frames (< 15% valid coverage).",
            features=feats,
            explanations=["ENF trace missing or too weak for distributional/phase analysis."],
        )

    score = classifier.predict_score(feats) if classifier is not None else _heuristic_enf_score(feats)
    snr = feats.get("enf_harmonic_snr_mean_db", float("nan"))
    conf = float(np.clip(valid_frac * (0.85 if reference_available else 0.65), 0.1, 0.95))
    if np.isfinite(snr):
        conf = float(np.clip(conf * (0.6 + 0.4 * np.clip((snr + 5.0) / 20.0, 0.0, 1.0)), 0.1, 0.95))

    explanations: list[str] = []
    if np.isfinite(feats.get("enf_p25_hz", float("nan"))) and np.isfinite(feats.get("enf_iqr_mhz", float("nan"))):
        explanations.append(
            f"ENF 25th percentile={feats['enf_p25_hz']:.4f} Hz, IQR={feats['enf_iqr_mhz']:.2f} mHz."
        )
    if np.isfinite(feats.get("enf_spectral_bandwidth_hz", float("nan"))):
        explanations.append(
            f"ENF spectral bandwidth={feats['enf_spectral_bandwidth_hz']:.4f} Hz, "
            f"phase jump fraction={feats.get('enf_phase_jump_fraction', 0.0):.3f}."
        )
    if not reference_available:
        explanations.append("No grid reference provided; ENF assessed via internal phase/harmonic coherence only.")

    return StreamEvidence(
        stream_name="enf",
        applicable=True,
        score=score,
        confidence=conf,
        weight_hint=1.0 if reference_available else 0.75,
        features=feats,
        explanations=explanations,
    )
