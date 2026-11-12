"""Synthetic RAW reference session in the CONTRACTS §2.1 on-disk format."""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from app.dsp.types import FrequencyTrace
from app.synthetic.audio import _add_harmonic, _interp_f0


@dataclass
class ReferenceSynthParams:
    fs_hz: float = 2000.0
    block_samples: int = 1000
    adc_bits: int = 12
    amplitude_counts: float = 1200.0
    offset_counts: float = 2048.0
    noise_counts: float = 8.0
    harmonic3_ratio: float = 0.03
    fs_error_ppm: float = 0.0
    host_latency_ms_mean: float = 20.0
    host_latency_ms_std: float = 8.0
    gaps: list = field(default_factory=list)       # [(start_s, end_s)]
    clip: list = field(default_factory=list)       # [(start_s, end_s)]
    flatline: list = field(default_factory=list)   # [(start_s, end_s)]
    reset_at_s: list = field(default_factory=list)


_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _dt_to_ns(dt: datetime) -> int:
    td = dt - _EPOCH
    return (td.days * 86_400 + td.seconds) * 1_000_000_000 + td.microseconds * 1_000


def write_reference_session(out_dir, f0_trace: FrequencyTrace,
                            params: ReferenceSynthParams, *,
                            session_id: str,
                            device_id: str = "SAMAY-ESP32-SYNTH",
                            seed: int = 0) -> dict:
    """Write manifest.json, blocks.jsonl, samples.bin. Return truth dict."""
    if params.fs_hz < 1000:
        raise ValueError("fs_hz must be >= 1000")
    if not (1 <= params.adc_bits <= 16):
        raise ValueError("adc_bits must be in [1, 16]")
    if params.block_samples < 1:
        raise ValueError("block_samples must be >= 1")
    if f0_trace.t0_utc is None:
        raise ValueError("f0_trace.t0_utc is required")

    start_utc = f0_trace.t0_utc
    duration_s = float(f0_trace.duration_s)
    if duration_s <= 0:
        raise ValueError("f0_trace has zero duration")
    fs_true = float(params.fs_hz) * (1.0 + float(params.fs_error_ppm) * 1e-6)
    n_total = int(round(duration_s * fs_true))
    if n_total < 1:
        raise ValueError("session too short")

    ss = np.random.SeedSequence(int(seed))
    ss_noise, ss_host = ss.spawn(2)

    # Synthetic waveform at the TRUE sample times
    t_sample = np.arange(n_total, dtype=np.float64) / fs_true
    f0_at = _interp_f0(f0_trace, t_sample)

    signal = np.zeros(n_total, dtype=np.float64)
    _add_harmonic(signal, f0_at, fs_true, 1, 0.0, float(params.amplitude_counts))
    if params.harmonic3_ratio > 0:
        _add_harmonic(signal, f0_at, fs_true, 3, 0.0,
                      float(params.amplitude_counts) * float(params.harmonic3_ratio))

    if params.noise_counts > 0:
        rng_noise = np.random.default_rng(ss_noise)
        signal += rng_noise.normal(0.0, float(params.noise_counts), size=n_total)

    # Clipping injection: inflate amplitude so ADC saturates
    for (s0, s1) in params.clip:
        if s1 <= s0:
            continue
        i0 = max(0, int(round(s0 * fs_true)))
        i1 = min(n_total, int(round(s1 * fs_true)))
        if i1 > i0:
            signal[i0:i1] = signal[i0:i1] * 4.0

    # Flatline injection: replace with constant mid-scale (=> zero AC)
    for (s0, s1) in params.flatline:
        if s1 <= s0:
            continue
        i0 = max(0, int(round(s0 * fs_true)))
        i1 = min(n_total, int(round(s1 * fs_true)))
        if i1 > i0:
            signal[i0:i1] = 0.0

    counts = np.round(signal + float(params.offset_counts)).astype(np.int64)
    max_count = 2 ** int(params.adc_bits) - 1
    np.clip(counts, 0, max_count, out=counts)
    counts_u16 = counts.astype(np.uint16)

    # Dropped-sample mask (gaps)
    dropped = np.zeros(n_total, dtype=bool)
    for (s0, s1) in params.gaps:
        if s1 <= s0:
            continue
        i0 = max(0, int(round(s0 * fs_true)))
        i1 = min(n_total, int(round(s1 * fs_true)))
        if i1 > i0:
            dropped[i0:i1] = True

    # Device clock: ticks_us (mod 2^30) with optional device resets
    reset_list = sorted([float(r) for r in params.reset_at_s])
    if reset_list:
        rt = np.array(reset_list, dtype=np.float64)
        idx = np.searchsorted(rt, t_sample, side="right") - 1
        base = np.where(idx >= 0, rt[np.maximum(idx, 0)], 0.0)
        ticks_us_true = (((t_sample - base) * 1e6).astype(np.int64)) % (2 ** 30)
    else:
        ticks_us_true = ((t_sample * 1e6).astype(np.int64)) % (2 ** 30)

    # Iterate blocks
    rng_host = np.random.default_rng(ss_host)
    blocks = []
    written_blocks: list[np.ndarray] = []
    offset = 0
    seq = 0
    i = 0
    prev_block_t_end = 0.0
    while i < n_total:
        b_start = i
        b_end = min(i + int(params.block_samples), n_total)
        block_len = b_end - b_start
        block_t_end = b_end / fs_true
        i = b_end

        # A block overlapping any gap is entirely absent
        if np.any(dropped[b_start:b_end]):
            seq += 1
            prev_block_t_end = block_t_end
            continue

        ticks_start = int(ticks_us_true[b_start])
        ticks_end = int(ticks_us_true[b_end - 1])

        latency_ms = float(rng_host.normal(params.host_latency_ms_mean,
                                           params.host_latency_ms_std))
        if latency_ms < 0:
            latency_ms = 0.0
        host_utc = start_utc + timedelta(seconds=float(block_t_end) + latency_ms / 1000.0)
        host_utc_ns = _dt_to_ns(host_utc)
        host_monotonic_ns = int((float(block_t_end) + latency_ms / 1000.0) * 1e9)

        flag = 0
        if reset_list:
            if any(prev_block_t_end < r <= block_t_end for r in reset_list):
                flag |= 4

        blocks.append({
            "seq": int(seq),
            "sample_index": int(b_start),
            "n_samples": int(block_len),
            "ticks_us_start": int(ticks_start),
            "ticks_us_end": int(ticks_end),
            "host_utc_ns": int(host_utc_ns),
            "host_monotonic_ns": int(host_monotonic_ns),
            "flags": int(flag),
            "offset_samples": int(offset),
        })
        written_blocks.append(counts_u16[b_start:b_end])
        offset += block_len
        prev_block_t_end = block_t_end
        seq += 1

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if written_blocks:
        samples_all = np.concatenate(written_blocks)
    else:
        samples_all = np.empty(0, dtype=np.uint16)
    # uint16 little-endian on disk
    if sys.byteorder != "little":
        samples_all = samples_all.astype("<u2")
    (out_dir / "samples.bin").write_bytes(samples_all.tobytes())

    with open(out_dir / "blocks.jsonl", "w", encoding="utf-8") as f:
        for b in blocks:
            f.write(json.dumps(b, separators=(",", ":")) + "\n")

    # anchor_utc = true sample-0 time + mean latency (receiver bias)
    anchor_utc = start_utc + timedelta(milliseconds=float(params.host_latency_ms_mean))
    end_utc = start_utc + timedelta(seconds=duration_s)
    manifest = {
        "session_id": str(session_id),
        "device_id": str(device_id),
        "firmware_version": "0.1.0-synth",
        "measurement_interface": "SYNTHETIC",
        "calibration_id": "SYNTH-NONE",
        "data_kind": "synthetic",
        "sample_dtype": "uint16_le",
        "adc_bits": int(params.adc_bits),
        "fs_nominal_hz": float(params.fs_hz),
        "start_utc": start_utc.isoformat().replace("+00:00", "Z"),
        "end_utc": end_utc.isoformat().replace("+00:00", "Z"),
        "clock_sync_source": "ntp",
        "clock_uncertainty_ms": 50.0,
        "anchor_sample_index": 0,
        "anchor_utc": anchor_utc.isoformat().replace("+00:00", "Z"),
        "raw_file_sha256": None,
        "notes": "Synthetic reference session for SAMAY testing.",
    }
    with open(out_dir / "manifest.json", "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    return {
        "session_id": str(session_id),
        "fs_true_hz": float(fs_true),
        "gaps_s": [tuple(g) for g in params.gaps],
        "clip_s": [tuple(c) for c in params.clip],
        "flatline_s": [tuple(fl) for fl in params.flatline],
        "reset_s": list(params.reset_at_s),
        "f0_truth_t_s": np.array(f0_trace.t_s, dtype=np.float64, copy=True),
        "f0_truth_hz": np.array(f0_trace.freq_hz, dtype=np.float64, copy=True),
    }
