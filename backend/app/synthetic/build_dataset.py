"""Build the SAMAY synthetic exhibition + test dataset.

CLI:
    python -m app.synthetic.build_dataset --out datasets/synthetic --seed 42
    python -m app.synthetic.build_dataset --out datasets/synthetic --seed 42 --quick
    python -m app.synthetic.build_dataset --out datasets/synthetic --seed 42 --fs 16000
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from app.dsp.types import FrequencyTrace
from app.synthetic.audio import AudioSynthParams, HarmonicSpec, synthesize_enf_audio, write_wav
from app.synthetic.edits import apply_cut, apply_splice, apply_speed_change
from app.synthetic.grid import GridParams, make_grid_trace
from app.synthetic.reference import ReferenceSynthParams, write_reference_session

GEN_VERSION = "0.1.0"


def _iso(dt):
    if dt is None:
        return None
    return dt.isoformat().replace("+00:00", "Z")


def _extract_grid(f0_ref: FrequencyTrace, offset_s: float, duration_s: float,
                  step_s: float = 1.0) -> FrequencyTrace:
    i0 = int(round(offset_s / step_s))
    n = int(round(duration_s / step_s)) + 1  # inclusive endpoint
    i1 = i0 + n
    if i1 > len(f0_ref.t_s):
        raise ValueError(f"offset+{duration_s}s exceeds reference length")
    t_local = np.arange(n, dtype=np.float64) * step_s
    t0 = f0_ref.t0_utc + timedelta(seconds=offset_s)
    return FrequencyTrace(
        kind="reference",
        t_s=t_local,
        freq_hz=np.array(f0_ref.freq_hz[i0:i1], dtype=np.float64, copy=True),
        sigma_hz=np.array(f0_ref.sigma_hz[i0:i1], dtype=np.float64, copy=True),
        quality=np.array(f0_ref.quality[i0:i1], dtype=np.float64, copy=True),
        valid=np.array(f0_ref.valid[i0:i1], dtype=bool, copy=True),
        step_s=step_s,
        t0_utc=t0,
        data_kind="synthetic",
    )


def _write_truth(sc_dir: Path, truth: dict) -> None:
    with open(sc_dir / "truth.json", "w", encoding="utf-8") as f:
        json.dump(truth, f, indent=2)


def _common_truth(scenario_id: str, seed: int, ref_id: str, true_start_utc,
                  true_duration_s: float, claimed_interval_utc, params: AudioSynthParams,
                  edits: list, hint: str) -> dict:
    harmonics = [{"k": int(h.k), "enf_to_noise_db": float(h.enf_to_noise_db)}
                 for h in params.harmonics]
    return {
        "scenario_id": scenario_id,
        "data_kind": "synthetic",
        "seed": int(seed),
        "audio_file": "audio.wav",
        "reference_session_id": ref_id,
        "true_start_utc": _iso(true_start_utc),
        "true_duration_s": float(true_duration_s),
        "claimed_interval_utc": ([_iso(t) for t in claimed_interval_utc]
                                 if claimed_interval_utc else None),
        "harmonics": harmonics,
        "enf_to_noise_db": {str(h["k"]): h["enf_to_noise_db"] for h in harmonics},
        "edits": edits,
        "expected_status_hint": hint,
    }


def build(out_dir, *, seed: int = 42, fs: int = 8000, quick: bool = False) -> dict:
    if fs < 1000:
        raise ValueError("fs must be >= 1000")
    if fs not in (8000, 16000, 48000, 4000, 2000):
        # Allow small fs for tests; warn not enforced
        pass

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    ref_duration_s = 20 * 60 if quick else 2 * 3600
    scenario_duration_s = 4 * 60 if quick else 10 * 60
    offset_s = 7 * 60 if quick else 37 * 60
    claim_shift_min = 6 if quick else 45
    splice_offset_s = offset_s + (12 * 60 if quick else 30 * 60)

    start_utc = datetime(2026, 11, 10, 10, 0, 0, tzinfo=timezone.utc)

    # Reference grid trace
    grid_params = GridParams()
    f0_ref = make_grid_trace(ref_duration_s, 1.0, params=grid_params,
                             seed=seed, t0_utc=start_utc)
    ref_id = f"REF-SYNTH-{seed}"
    ref_dir = out_dir / "reference"
    write_reference_session(
        ref_dir, f0_ref,
        ReferenceSynthParams(fs_hz=2000.0, block_samples=1000),
        session_id=ref_id, seed=seed,
    )

    # Prerecorded reference trace CSV (CONTRACTS §2.2)
    ref_csv = out_dir / "reference_trace.csv"
    with open(ref_csv, "w", encoding="utf-8") as f:
        f.write("timestamp_utc,frequency_hz\n")
        for i in range(len(f0_ref.t_s)):
            ts = start_utc + timedelta(seconds=float(f0_ref.t_s[i]))
            f.write(f"{_iso(ts)},{float(f0_ref.freq_hz[i]):.6f}\n")

    # ---- Scenario A: original ----
    f0_a = _extract_grid(f0_ref, offset_s, scenario_duration_s)
    true_start_a = start_utc + timedelta(seconds=offset_s)
    audio_params_a = AudioSynthParams(fs_hz=float(fs), harmonics=[
        HarmonicSpec(2, -10.0), HarmonicSpec(3, -16.0), HarmonicSpec(4, -20.0),
    ])
    samples_a, _ = synthesize_enf_audio(f0_a, audio_params_a,
                                        duration_s=scenario_duration_s, seed=seed)
    sc_a = out_dir / "A_original"
    sc_a.mkdir(exist_ok=True)
    write_wav(sc_a / "audio.wav", samples_a, fs)
    _write_truth(sc_a, _common_truth(
        "A_original", seed, ref_id, true_start_a, scenario_duration_s,
        None, audio_params_a, [], "CONSISTENT_WITH_CLAIMED_INTERVAL"))

    # ---- Scenario B: edited cut (4 s at 40%) ----
    sc_b = out_dir / "B_edited_cut"
    sc_b.mkdir(exist_ok=True)
    cut_start = 0.4 * scenario_duration_s
    y_b, truth_cut = apply_cut(samples_a, float(fs), cut_start, cut_start + 4.0,
                               crossfade_ms=0.0)
    write_wav(sc_b / "audio.wav", y_b, fs)
    edits_b = [{"type": truth_cut.type,
                "t_start_s": truth_cut.t_start_s,
                "t_end_s": truth_cut.t_end_s,
                "params": truth_cut.params}]
    _write_truth(sc_b, _common_truth(
        "B_edited_cut", seed, ref_id, true_start_a, len(y_b) / fs,
        None, audio_params_a, edits_b, "EDIT_INDICATORS"))

    # ---- Scenario B2: splice from a different grid time ----
    f0_other = _extract_grid(f0_ref, splice_offset_s, 6.0)
    samples_other, _ = synthesize_enf_audio(f0_other, audio_params_a,
                                            duration_s=6.0, seed=seed + 1)
    i_spl = int(round(0.5 * scenario_duration_s * fs))
    if i_spl + len(samples_other) > len(samples_a):
        raise ValueError("splice segment does not fit in A")
    xb = np.concatenate([
        samples_a[:i_spl],
        samples_other,
        samples_a[i_spl + len(samples_other):],
    ])
    y_b2, truth_splice = apply_splice(samples_a, xb, float(fs), i_spl / fs,
                                      crossfade_ms=0.0)
    sc_b2 = out_dir / "B2_edited_splice"
    sc_b2.mkdir(exist_ok=True)
    write_wav(sc_b2 / "audio.wav", y_b2, fs)
    edits_b2 = [{"type": truth_splice.type,
                 "t_start_s": truth_splice.t_start_s,
                 "t_end_s": truth_splice.t_end_s,
                 "params": truth_splice.params}]
    _write_truth(sc_b2, _common_truth(
        "B2_edited_splice", seed, ref_id, true_start_a, len(y_b2) / fs,
        None, audio_params_a, edits_b2, "EDIT_INDICATORS"))

    # ---- Scenario B3: speed change 1.015 ----
    y_b3, truth_speed = apply_speed_change(samples_a, float(fs), 1.015)
    sc_b3 = out_dir / "B3_speed"
    sc_b3.mkdir(exist_ok=True)
    write_wav(sc_b3 / "audio.wav", y_b3, fs)
    edits_b3 = [{"type": truth_speed.type,
                 "t_start_s": truth_speed.t_start_s,
                 "t_end_s": truth_speed.t_end_s,
                 "params": truth_speed.params}]
    _write_truth(sc_b3, _common_truth(
        "B3_speed", seed, ref_id, true_start_a, len(y_b3) / fs,
        None, audio_params_a, edits_b3, "EDIT_INDICATORS"))

    # ---- Scenario C: wrong claim (audio == A) ----
    sc_c = out_dir / "C_wrong_claim"
    sc_c.mkdir(exist_ok=True)
    write_wav(sc_c / "audio.wav", samples_a, fs)
    claim_shift = timedelta(minutes=claim_shift_min)
    claimed = (true_start_a + claim_shift,
               true_start_a + claim_shift + timedelta(seconds=scenario_duration_s))
    _write_truth(sc_c, _common_truth(
        "C_wrong_claim", seed, ref_id, true_start_a, scenario_duration_s,
        claimed, audio_params_a, [], "INCONSISTENT_WITH_CLAIMED_INTERVAL"))

    # ---- Scenario D: no ENF ----
    audio_params_d = AudioSynthParams(fs_hz=float(fs), harmonics=[],
                                      noise_kind="speech_like", noise_rms=0.05)
    samples_d, _ = synthesize_enf_audio(f0_a, audio_params_d,
                                        duration_s=scenario_duration_s, seed=seed)
    sc_d = out_dir / "D_no_enf"
    sc_d.mkdir(exist_ok=True)
    write_wav(sc_d / "audio.wav", samples_d, fs)
    truth_d = _common_truth(
        "D_no_enf", seed, ref_id, None, scenario_duration_s,
        None, audio_params_d, [], "INCONCLUSIVE")
    _write_truth(sc_d, truth_d)

    # ---- Scenario E: weak ENF ----
    # -32 dB ENF-to-noise is NOT weak for a narrowband tracker: at fs=8000 with a
    # ~1 Hz resolution band the processing gain is ~36 dB per 1 s frame plus ~15 dB
    # of averaging over 240 s, so the measured narrowband SNR was 23.2/19.4/15.5 dB
    # at -32 dB (usable: 15 dB above the 8 dB gate, and the recovered trace matched
    # the true interval with rho = 0.985).  -48/-52/-56 dB lands at 7.5/5.9/5.1 dB,
    # i.e. below the 8 dB usability gate, which is what "weak ENF" means in the
    # contract's own terms (QualityConfig.snr_usable_db / snr_weak_db).
    audio_params_e = AudioSynthParams(fs_hz=float(fs), harmonics=[
        HarmonicSpec(2, -48.0), HarmonicSpec(3, -52.0), HarmonicSpec(4, -56.0),
    ])
    samples_e, _ = synthesize_enf_audio(f0_a, audio_params_e,
                                        duration_s=scenario_duration_s, seed=seed)
    sc_e = out_dir / "E_weak_enf"
    sc_e.mkdir(exist_ok=True)
    write_wav(sc_e / "audio.wav", samples_e, fs)
    _write_truth(sc_e, _common_truth(
        "E_weak_enf", seed, ref_id, true_start_a, scenario_duration_s,
        None, audio_params_e, [], "INCONCLUSIVE"))

    # ---- Scenario F: interferer at 133 Hz, -6 dB ----
    audio_params_f = AudioSynthParams(
        fs_hz=float(fs),
        harmonics=[HarmonicSpec(2, -10.0), HarmonicSpec(3, -16.0), HarmonicSpec(4, -20.0)],
        interferer_hz=[133.0], interferer_db=-6.0,
    )
    samples_f, _ = synthesize_enf_audio(f0_a, audio_params_f,
                                        duration_s=scenario_duration_s, seed=seed)
    sc_f = out_dir / "F_interferer"
    sc_f.mkdir(exist_ok=True)
    write_wav(sc_f / "audio.wav", samples_f, fs)
    _write_truth(sc_f, _common_truth(
        "F_interferer", seed, ref_id, true_start_a, scenario_duration_s,
        None, audio_params_f, [], "CONSISTENT_WITH_CLAIMED_INTERVAL"))

    # ---- Scenario G: 90 s short clip ----
    short_dur = 90.0
    if short_dur > scenario_duration_s:
        short_dur = scenario_duration_s
    n_short = int(round(short_dur * fs))
    samples_g = samples_a[:n_short]
    sc_g = out_dir / "G_short_90s"
    sc_g.mkdir(exist_ok=True)
    write_wav(sc_g / "audio.wav", samples_g, fs)
    _write_truth(sc_g, _common_truth(
        "G_short_90s", seed, ref_id, true_start_a, n_short / fs,
        None, audio_params_a, [], "INCONCLUSIVE"))

    manifest = {
        "data_kind": "synthetic",
        "seed": int(seed),
        "fs_hz": int(fs),
        "quick": bool(quick),
        "generator_version": GEN_VERSION,
        "reference_session_id": ref_id,
        "reference_start_utc": _iso(start_utc),
        "reference_duration_s": float(ref_duration_s),
        "scenarios": [
            "A_original", "B_edited_cut", "B2_edited_splice", "B3_speed",
            "C_wrong_claim", "D_no_enf", "E_weak_enf", "F_interferer", "G_short_90s",
        ],
    }
    with open(out_dir / "manifest.json", "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2)

    return manifest


def main() -> None:
    ap = argparse.ArgumentParser(description="Build SAMAY synthetic dataset")
    ap.add_argument("--out", type=str, required=True)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--fs", type=int, default=8000)
    ap.add_argument("--quick", action="store_true")
    args = ap.parse_args()
    m = build(args.out, seed=args.seed, fs=args.fs, quick=args.quick)
    print(f"built {len(m['scenarios'])} scenarios into {args.out}")


if __name__ == "__main__":
    main()
