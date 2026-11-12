"""Converters between internal FrequencyTrace (numpy) and TraceModel (JSON). CONTRACT v1.0."""
from __future__ import annotations

import math
from typing import Optional

import numpy as np

from app.dsp.types import AudioData, FrequencyTrace
from app.schemas.science import AudioInfo, TraceModel


def _to_list(arr: Optional[np.ndarray]) -> Optional[list[Optional[float]]]:
    if arr is None:
        return None
    return [None if not math.isfinite(float(v)) else float(v) for v in np.asarray(arr, dtype=np.float64)]


def _from_list(vals: Optional[list[Optional[float]]]) -> Optional[np.ndarray]:
    if vals is None:
        return None
    return np.array([np.nan if v is None else float(v) for v in vals], dtype=np.float64)


def trace_to_model(tr: FrequencyTrace) -> TraceModel:
    return TraceModel(
        kind=tr.kind,
        harmonic=tr.harmonic,
        step_s=tr.step_s,
        t0_utc=tr.t0_utc,
        t_s=[float(v) for v in tr.t_s],
        freq_hz=_to_list(tr.freq_hz),
        sigma_hz=_to_list(tr.sigma_hz),
        quality=_to_list(tr.quality),
        valid=[bool(v) for v in tr.valid],
        raw_freq_hz=_to_list(tr.raw_freq_hz),
        snr_db=_to_list(tr.snr_db),
        data_kind=tr.data_kind,
        meta=dict(tr.meta),
    )


def model_to_trace(m: TraceModel) -> FrequencyTrace:
    return FrequencyTrace(
        kind=m.kind,
        t_s=np.array(m.t_s, dtype=np.float64),
        freq_hz=_from_list(m.freq_hz),
        sigma_hz=_from_list(m.sigma_hz),
        quality=_from_list(m.quality),
        valid=np.array(m.valid, dtype=bool),
        step_s=m.step_s,
        t0_utc=m.t0_utc,
        harmonic=m.harmonic,
        raw_freq_hz=_from_list(m.raw_freq_hz),
        snr_db=_from_list(m.snr_db),
        data_kind=m.data_kind,
        meta=dict(m.meta),
    )


def audio_to_info(a: AudioData) -> AudioInfo:
    return AudioInfo(
        evidence_id=a.evidence_id,
        source_sha256=a.source_sha256,
        sample_rate_hz=a.sample_rate_hz,
        n_channels_original=a.n_channels_original,
        channel_used=a.channel_used,
        duration_s=a.duration_s,
        bit_depth=a.bit_depth,
        codec=a.codec,
        start_utc=a.start_utc,
        start_utc_uncertainty_ms=a.start_utc_uncertainty_ms,
        data_kind=a.data_kind,
        transformations=list(a.transformations),
    )
