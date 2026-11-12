"""Synthetic ENF-bearing audio. All output labelled data_kind='synthetic'."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import numpy as np
from scipy.interpolate import PchipInterpolator
from scipy.signal import butter, sosfiltfilt

from app.dsp.types import FrequencyTrace


@dataclass
class HarmonicSpec:
    k: int
    enf_to_noise_db: float
    phase0_rad: float = 0.0


@dataclass
class AudioSynthParams:
    fs_hz: float = 8000.0
    harmonics: list = field(default_factory=lambda: [
        HarmonicSpec(2, -10.0), HarmonicSpec(3, -16.0), HarmonicSpec(4, -20.0),
    ])
    noise_kind: str = "speech_like"  # "white" | "pink" | "speech_like"
    noise_rms: float = 0.05
    speech_burst_rate_hz: float = 3.0
    interferer_hz: list = field(default_factory=list)
    interferer_db: float = -12.0
    peak_normalize: float = 0.9


def _interp_f0(f0_trace: FrequencyTrace, t_out: np.ndarray,
               chunk: int = 2_000_000) -> np.ndarray:
    """PCHIP interpolation with hold-at-ends extrapolation; chunked for memory."""
    t_in = np.asarray(f0_trace.t_s, dtype=np.float64)
    y_in = np.asarray(f0_trace.freq_hz, dtype=np.float64)
    valid = np.asarray(f0_trace.valid, dtype=bool) & np.isfinite(y_in)
    t_v = t_in[valid]
    y_v = y_in[valid]
    if t_v.size == 0:
        raise ValueError("f0 trace has no valid samples")
    if t_v.size == 1:
        return np.full(t_out.shape, float(y_v[0]), dtype=np.float64)
    interp = PchipInterpolator(t_v, y_v, extrapolate=False)
    n = int(t_out.shape[0])
    out = np.empty(n, dtype=np.float64)
    for s in range(0, n, chunk):
        e = min(s + chunk, n)
        tc = np.asarray(t_out[s:e], dtype=np.float64)
        yi = interp(tc)
        yi = np.where(tc < t_v[0], y_v[0], yi)
        yi = np.where(tc > t_v[-1], y_v[-1], yi)
        out[s:e] = yi
    return out


def _add_harmonic(total: np.ndarray, f0: np.ndarray, fs: float, k: int,
                  phase0: float, amp: float, chunk: int = 2_000_000) -> np.ndarray:
    """In-place total += amp * cos(phase0 + 2*pi*k*integral f0 dt). Chunked."""
    n = int(f0.shape[0])
    if n == 0 or amp == 0.0:
        return total
    phase = float(phase0)
    dt = 1.0 / float(fs)
    two_pi_k = 2.0 * np.pi * float(k)
    for s in range(0, n, chunk):
        e = min(s + chunk, n)
        f_chunk = np.asarray(f0[s:e], dtype=np.float64)
        csum = np.cumsum(f_chunk)
        phase_local = two_pi_k * dt * (csum - 0.5 * f_chunk[0] - 0.5 * f_chunk)
        phase_arr = phase + phase_local
        total[s:e] += amp * np.cos(phase_arr)
        phase = float(phase_arr[-1])
        if e < n:
            phase += two_pi_k * dt * 0.5 * (float(f0[e - 1]) + float(f0[e]))
    return total


def _make_noise(n: int, fs: float, params: AudioSynthParams,
                rng: np.random.Generator) -> np.ndarray:
    kind = params.noise_kind
    target = float(params.noise_rms)
    if kind == "white":
        x = rng.normal(0.0, 1.0, size=n)
        sd = float(np.std(x))
        return target * (x / sd) if sd > 0 else x * 0.0
    if kind == "pink":
        x = rng.normal(0.0, 1.0, size=n)
        X = np.fft.rfft(x)
        freqs = np.fft.rfftfreq(n, 1.0 / float(fs))
        f_use = np.maximum(freqs, 1.0)
        X = X / np.sqrt(f_use)
        x = np.fft.irfft(X, n=n)
        sd = float(np.std(x))
        return target * (x / sd) if sd > 0 else x * 0.0
    if kind == "speech_like":
        # Broadband floor
        floor = rng.normal(0.0, 1.0, size=n)
        sd_floor = float(np.std(floor))
        floor = (0.3 * target * (floor / sd_floor)) if sd_floor > 0 else np.zeros(n)
        # Speech bursts: band-limited noise, AM-enveloped
        x = rng.normal(0.0, 1.0, size=n)
        f_lo = 300.0
        f_hi = min(3400.0, fs / 2.0 * 0.95)
        if f_hi > f_lo:
            sos = butter(4, [f_lo, f_hi], btype="band", fs=fs, output="sos")
            x = sosfiltfilt(sos, x)
        t = np.arange(n, dtype=np.float64) / float(fs)
        phase0 = float(rng.uniform(0.0, 2.0 * np.pi))
        env = 0.5 * (1.0 + np.sin(2.0 * np.pi * float(params.speech_burst_rate_hz) * t + phase0))
        env = env ** 2
        x = x * env
        sd_x = float(np.std(x))
        speech_rms = float(np.sqrt(max(target ** 2 - (0.3 * target) ** 2, 0.0)))
        speech = (speech_rms * (x / sd_x)) if sd_x > 0 else np.zeros(n)
        return floor + speech
    raise ValueError(f"unknown noise_kind {kind!r}")


# Amplitude reference used only when noise_rms == 0 (ratio undefined there).
_REFERENCE_NOISE_RMS = 0.05


def synthesize_enf_audio(f0_trace: FrequencyTrace, params: AudioSynthParams, *,
                         duration_s: Optional[float] = None,
                         seed: int = 0) -> tuple[np.ndarray, dict]:
    """Synthesize ENF-bearing audio. Returns (samples_in_[-1,1], truth_dict)."""
    if params.fs_hz < 1000:
        raise ValueError("fs_hz must be >= 1000")
    if duration_s is not None and duration_s <= 0:
        raise ValueError("duration_s must be > 0")
    fs = float(params.fs_hz)
    if duration_s is None:
        duration_s = float(f0_trace.duration_s)
        if duration_s <= 0:
            raise ValueError("f0_trace has zero duration")
    n = int(round(duration_s * fs))
    if n < 1:
        raise ValueError("duration too short at this fs")

    # Harmonic amplitudes follow the requested ENF-to-noise ratio. With noise_rms=0
    # the ratio is undefined, so a fixed reference level scales the amplitudes while
    # the noise itself stays exactly zero (a noiseless signal must not be silent).
    amp_scale = float(params.noise_rms) if float(params.noise_rms) > 0.0 else _REFERENCE_NOISE_RMS

    ss = np.random.SeedSequence(int(seed))
    ss_noise, ss_int = ss.spawn(2)

    t_audio = np.arange(n, dtype=np.float64) / fs
    f0_at = _interp_f0(f0_trace, t_audio)

    total = np.zeros(n, dtype=np.float64)
    harmonic_truth = []
    for spec in params.harmonics:
        if spec.k < 1:
            raise ValueError("harmonic k must be >= 1")
        amp = amp_scale * (10.0 ** (float(spec.enf_to_noise_db) / 20.0)) * np.sqrt(2.0)
        _add_harmonic(total, f0_at, fs, int(spec.k), float(spec.phase0_rad), amp)
        harmonic_truth.append({"k": int(spec.k),
                               "enf_to_noise_db": float(spec.enf_to_noise_db)})

    total += _make_noise(n, fs, params, np.random.default_rng(ss_noise))

    if params.interferer_hz:
        rng_int = np.random.default_rng(ss_int)
        for hz in params.interferer_hz:
            phi0 = float(rng_int.uniform(0.0, 2.0 * np.pi))
            amp = amp_scale * (10.0 ** (float(params.interferer_db) / 20.0)) * np.sqrt(2.0)
            total += amp * np.cos(2.0 * np.pi * float(hz) * t_audio + phi0)

    peak = float(np.max(np.abs(total))) if n > 0 else 0.0
    peak_scale = (float(params.peak_normalize) / peak) if peak > 0 else 1.0
    samples = total * peak_scale

    truth = {
        "fs_hz": fs,
        "n_samples": int(n),
        "harmonics": harmonic_truth,
        "f0_truth_t_s": np.array(f0_trace.t_s, dtype=np.float64, copy=True),
        "f0_truth_hz": np.array(f0_trace.freq_hz, dtype=np.float64, copy=True),
        "peak_scale": float(peak_scale),
    }
    return samples, truth


def write_wav(path, samples: np.ndarray, fs_hz: float, *, subtype: str = "PCM_24") -> None:
    import soundfile as sf
    arr = np.asarray(samples, dtype=np.float64)
    if arr.ndim != 1:
        raise ValueError("write_wav expects 1-D mono samples")
    sf.write(str(path), arr, int(fs_hz), subtype=subtype)
