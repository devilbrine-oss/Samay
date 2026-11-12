// Deterministic, seeded placeholder generators (NO Math.random). Contract-valid.
import type {
  AudioInfo, DataKind, EditResult, ExtractionResult, FinalResult, HarmonicQuality,
  JobState, JobStatus, MatchResult, QualityResult, ReferenceResult, SpectrogramView,
  Status, TraceModel,
} from "@/lib/schemas";

const WARNING = "Placeholder data — not a SAMAY measurement";
const PK: DataKind = "placeholder";
const T0 = "2026-01-01T00:00:00.000Z";
const HASH = "0".repeat(64);
const VER = "0.1.0";

export function rng(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a |= 0;
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}
function gaussian(r: () => number): number {
  const u = Math.max(r(), 1e-9);
  return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * r());
}

// 10-min reference trace, OU-like around 50 Hz, one 30 s invalid gap.
export function referenceTrace(seed = 7, n = 600, step = 1): TraceModel {
  const r = rng(seed);
  const t_s: number[] = [];
  const freq: (number | null)[] = [];
  const sigma: (number | null)[] = [];
  const quality: (number | null)[] = [];
  const valid: boolean[] = [];
  let x = 50.0;
  for (let i = 0; i < n; i++) {
    x += 0.08 * (50 - x) + 0.004 * gaussian(r);
    const gap = i >= 240 && i < 270;
    t_s.push(i * step + step / 2);
    freq.push(gap ? null : x);
    sigma.push(gap ? null : 0.003);
    quality.push(gap ? null : 0.9);
    valid.push(!gap);
  }
  return {
    kind: "reference", harmonic: 1, step_s: step, t0_utc: T0, t_s, freq_hz: freq,
    sigma_hz: sigma, quality, valid, raw_freq_hz: null, snr_db: null, data_kind: PK,
    meta: { warning: WARNING },
  };
}

export function referenceEstimatorB(seed = 11, n = 600, step = 1): TraceModel {
  const a = referenceTrace(seed, n, step);
  const r = rng(seed + 1);
  return {
    ...a,
    freq_hz: a.freq_hz.map((f) => (f === null ? null : f + 0.0006 * gaussian(r))),
    meta: { warning: WARNING, estimator: "B" },
  };
}

export function referenceResult(seed = 7): ReferenceResult {
  return {
    session_id: "REF-PLACEHOLDER-001", device_id: "SAMAY-PLACEHOLDER",
    source_kind: "prerecorded_trace", data_kind: PK, calibration_id: null,
    trace: referenceTrace(seed), trace_estimator_b: referenceEstimatorB(seed + 4),
    health: {
      n_blocks: 600, n_samples: 1_200_000, clip_ratio: 0.001, peak_to_peak_counts: 3200,
      flatline_fraction: 0.0, noise_rms_counts: 12, estimator_disagreement_rms_mhz: 0.6,
      fs_nominal_hz: 2000, fs_est_hz: 2000.02, clock_uncertainty_ms: 25,
      time_mapping_method: "host_utc_ns (NTP)",
      gaps: [{ start_utc: null, end_utc: null, start_s: 240, end_s: 270, reason: "missing samples" }],
      resets: 0, passed: true, warnings: [WARNING],
    },
    config: {}, algorithm_version: VER, config_hash: HASH, precision_claim: "not_validated",
  };
}

export const TRUE_LAG_S = 12;

export function audioFusedTrace(seed = 21, n = 600, step = 1): TraceModel {
  const ref = referenceTrace(7, n, step);
  const r = rng(seed);
  const shift = Math.round(TRUE_LAG_S / step);
  const freq = ref.freq_hz.map((f, i) => {
    const src = ref.freq_hz[i - shift];
    const base = src ?? f;
    return base === null ? null : base + 0.002 * gaussian(r);
  });
  return {
    kind: "audio_fused", harmonic: 1, step_s: step, t0_utc: T0, t_s: ref.t_s,
    freq_hz: freq, sigma_hz: ref.sigma_hz, quality: ref.quality, valid: ref.valid,
    raw_freq_hz: null, snr_db: ref.t_s.map(() => 18 + 2 * gaussian(r)), data_kind: PK,
    meta: { warning: WARNING, true_lag_s: TRUE_LAG_S },
  };
}

function harmonicTrace(k: number, seed = 21): TraceModel {
  const fused = audioFusedTrace(seed);
  return {
    ...fused, kind: "audio_harmonic", harmonic: k,
    raw_freq_hz: fused.freq_hz.map((f) => (f === null ? null : f * k)),
    meta: { warning: WARNING, harmonic: k },
  };
}

export function qualityResult(seed = 31): QualityResult {
  const r = rng(seed);
  const harmonic_quality: HarmonicQuality[] = [2, 3, 4].map((k) => ({
    harmonic: k, nominal_centre_hz: k * 50, snr_db_median: 22 - k * 3 + gaussian(r),
    snr_db_p10: 12 - k, peak_sharpness_median: 0.8, valid_fraction: 0.95 - k * 0.02,
    tracking_continuity: 0.9, freq0_std_hz: 0.004, usable: true,
  }));
  return {
    evidence_id: "AUD-PLACEHOLDER", quality_class: "usable", enf_detected: true,
    usable_harmonics: [2, 3, 4], harmonic_quality, clipping_ratio: 0.001,
    noise_floor_db: -60, spectral_entropy_median: 0.4, valid_window_fraction: 0.95,
    harmonic_consistency_hz: 0.005, reason_codes: ["SYNTHETIC_DATA"], reasons: [WARNING],
    ml_quality: null, algorithm_version: VER, config_hash: HASH,
  };
}

export function extractionResult(seed = 21): ExtractionResult {
  const audio: AudioInfo = {
    evidence_id: "AUD-PLACEHOLDER", source_sha256: HASH, sample_rate_hz: 16000,
    n_channels_original: 1, channel_used: "0", duration_s: 600, bit_depth: 16,
    codec: "PCM_WAV", start_utc: T0, start_utc_uncertainty_ms: 200, data_kind: PK,
    transformations: [],
  };
  return {
    analysis_id: "AN-PLACEHOLDER", evidence_id: "AUD-PLACEHOLDER", audio,
    harmonic_traces: { "2": harmonicTrace(2, seed), "3": harmonicTrace(3, seed), "4": harmonicTrace(4, seed) },
    fused: audioFusedTrace(seed), fusion_weights: { "2": 0.5, "3": 0.3, "4": 0.2 },
    fusion_method: "inverse_variance", disagreement_mask: null, quality: qualityResult(),
    work_fs_hz: { "2": 240, "3": 360, "4": 480 }, config: {}, algorithm_version: VER,
    config_hash: HASH, runtime_s: 1.2,
  };
}

export function matchResult(seed = 41): MatchResult {
  const r = rng(seed);
  const lags: number[] = [];
  const rho: (number | null)[] = [];
  for (let lag = -300; lag <= 300; lag++) {
    lags.push(lag);
    rho.push(0.85 * Math.exp(-((lag - TRUE_LAG_S) ** 2) / 18) + 0.05 * gaussian(r));
  }
  const null_scores = Array.from({ length: 500 }, () => 0.1 * gaussian(r));
  return {
    analysis_id: "AN-PLACEHOLDER", reference_session_id: "REF-PLACEHOLDER-001", searched: true,
    search_start_utc: null, search_end_utc: null, n_lags_tested: 601,
    candidates: [
      { rank: 1, lag_s: TRUE_LAG_S, start_utc: null, end_utc: null, correlation: 0.86, overlap_count: 588, valid_fraction: 0.95, p_value: 1 / 501 },
      { rank: 2, lag_s: -180, start_utc: null, end_utc: null, correlation: 0.21, overlap_count: 588, valid_fraction: 0.95, p_value: null },
    ],
    best_correlation: 0.86, secondary_correlation: 0.21, null_method: "phase_randomized",
    null_replicates: 500, null_scores, empirical_p_value: 1 / 501,
    p_value_unavailable_reason: null, candidate_interval_utc: null, timestamp_uncertainty_ms: 25,
    uncertainty_status: "uncalibrated", uncertainty_components_ms: { reference_clock: 25 },
    correlation_curve: { lags_s: lags, rho }, claimed_interval_utc: null, claim_correlation: null,
    reference_coverage_fraction: 0.98, limitations: [WARNING],
    reason_codes: ["MATCH_SIGNIFICANT", "UNCERTAINTY_UNCALIBRATED", "SYNTHETIC_DATA"],
    config: {}, algorithm_version: VER, config_hash: HASH, runtime_s: 0.8,
  };
}

export function editResult(seed = 51): EditResult {
  const r = rng(seed);
  const t_s: number[] = [];
  const residual_z: (number | null)[] = [];
  const cusum_pos: (number | null)[] = [];
  const cusum_neg: (number | null)[] = [];
  let pos = 0;
  let neg = 0;
  for (let i = 0; i < 600; i++) {
    t_s.push(i + 0.5);
    const z = (i > 300 ? 0.4 : -0.05) + 0.3 * gaussian(r);
    residual_z.push(z);
    pos = Math.max(0, pos + z - 0.5);
    neg = Math.min(0, neg + z + 0.5);
    cusum_pos.push(pos);
    cusum_neg.push(neg);
  }
  return {
    analysis_id: "AN-PLACEHOLDER",
    events: [{
      event_id: "E1", time_start_s: 300, time_end_s: 302, utc_start: null, utc_end: null,
      detectors: ["cusum", "frequency_jump"], score: 6.5, class_hint: "cut_or_splice",
      features: { jump_z: 7.1 }, review_status: "candidate",
      note: "Suspicious signal discontinuity; not proof of deliberate editing.",
    }],
    series: { t_s, residual_z, cusum_pos, cusum_neg, phase_residual_z: null, phase_t_s: null },
    time_scale_estimate: 1.0, time_scale_sigma: 0.001, detector_validated: false,
    false_alarm_rate_per_min: null, limitations: [WARNING, "Edit detector is unvalidated."],
    reason_codes: ["EDIT_EVENTS_FLAGGED", "EDIT_DETECTOR_UNVALIDATED", "SYNTHETIC_DATA"],
    config: {}, algorithm_version: VER, config_hash: HASH,
  };
}

export function finalResult(status: Status, analysisId = "AN-PLACEHOLDER"): FinalResult {
  return {
    analysis_id: analysisId, evidence_id: "AUD-PLACEHOLDER", status, enf_detected: true,
    quality_class: "usable", usable_harmonics_hz: [100, 150, 200], candidate_interval_utc: null,
    correlation: 0.86, empirical_p_value: 1 / 501, timestamp_uncertainty_ms: 25, edit_events: [],
    limitations: [WARNING], algorithm_version: VER, timestamp_assessment: null,
    reason_codes: ["SYNTHETIC_DATA", "UNCERTAINTY_UNCALIBRATED"], claimed_interval_utc: null,
    uncertainty_status: "uncalibrated", data_provenance: { audio: PK, reference: PK },
    config_hash: HASH, created_utc: T0,
  };
}

export function jobStatus(analysisId = "AN-PLACEHOLDER", state: JobState = "completed"): JobStatus {
  return {
    analysis_id: analysisId, state, stage: "verdict", progress: state === "completed" ? 1 : 0.4,
    message: null, final_status: state === "completed" ? "CONSISTENT_WITH_CLAIMED_INTERVAL" : null,
    updated_utc: T0,
  };
}

export function spectrogramView(harmonic = 2, seed = 61): SpectrogramView {
  const r = rng(seed);
  const centre = harmonic * 50;
  const freqs = Array.from({ length: 40 }, (_, i) => centre - 2 + i * 0.1);
  const times = Array.from({ length: 60 }, (_, i) => i + 0.5);
  const mag_db = freqs.map((f) => times.map(() => -40 - 8 * ((f - centre) ** 2) + 2 * gaussian(r)));
  return { freqs_hz: freqs, times_s: times, mag_db, harmonic, data_kind: PK };
}

// Tiny deterministic 2 s WAV as a data URI so WaveSurfer works fully offline.
export function mockAudioDataUri(seed = 71): string {
  const fs = 8000;
  const n = fs * 2;
  const r = rng(seed);
  const buf = new ArrayBuffer(44 + n * 2);
  const view = new DataView(buf);
  const wstr = (off: number, s: string): void => {
    for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i));
  };
  wstr(0, "RIFF"); view.setUint32(4, 36 + n * 2, true); wstr(8, "WAVE"); wstr(12, "fmt ");
  view.setUint32(16, 16, true); view.setUint16(20, 1, true); view.setUint16(22, 1, true);
  view.setUint32(24, fs, true); view.setUint32(28, fs * 2, true); view.setUint16(32, 2, true);
  view.setUint16(34, 16, true); wstr(36, "data"); view.setUint32(40, n * 2, true);
  for (let i = 0; i < n; i++) {
    const v = Math.sin(2 * Math.PI * 220 * (i / fs)) * 0.3 + 0.02 * gaussian(r);
    view.setInt16(44 + i * 2, Math.max(-1, Math.min(1, v)) * 32767, true);
  }
  let binary = "";
  const u8 = new Uint8Array(buf);
  for (let i = 0; i < u8.length; i++) binary += String.fromCharCode(u8[i]);
  return `data:audio/wav;base64,${btoa(binary)}`;
}
