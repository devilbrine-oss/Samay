// Zod mirrors of app/schemas/science.py (CONTRACTS §5, authoritative) + API shapes.
// Datetimes = ISO strings; Optional -> .nullable(); result models .passthrough().
import { z } from "zod";

const iso = z.string().datetime({ offset: true });

export const DataKindSchema = z.enum(["live", "measured", "synthetic", "placeholder"]);
export type DataKind = z.infer<typeof DataKindSchema>;

export const StatusSchema = z.enum([
  "CONSISTENT_WITH_CLAIMED_INTERVAL",
  "INCONSISTENT_WITH_CLAIMED_INTERVAL",
  "EDIT_INDICATORS",
  "INCONCLUSIVE",
  "TECHNICAL_FAILURE",
]);
export type Status = z.infer<typeof StatusSchema>;

export const QualityClassSchema = z.enum(["usable", "weak", "unusable"]);
export type QualityClass = z.infer<typeof QualityClassSchema>;

export const TraceKindSchema = z.enum(["reference", "audio_harmonic", "audio_fused"]);
export type TraceKind = z.infer<typeof TraceKindSchema>;

export const JobStateSchema = z.enum(["pending", "running", "completed", "inconclusive", "failed"]);
export type JobState = z.infer<typeof JobStateSchema>;

export const ReasonCodeSchema = z.enum([
  "DECODE_FAILURE", "INVALID_INPUT", "NO_USABLE_ENF", "LOW_SNR", "SHORT_DURATION",
  "HARMONIC_DISAGREEMENT", "REFERENCE_MISSING", "REFERENCE_COVERAGE_INSUFFICIENT",
  "REFERENCE_QUALITY_FAILED", "REFERENCE_CLOCK_UNCERTAIN", "SEARCH_NOT_RUN",
  "NULL_UNAVAILABLE", "NOT_SIGNIFICANT", "AMBIGUOUS_CANDIDATES", "MATCH_SIGNIFICANT",
  "CLAIM_NOT_PROVIDED", "CLAIM_CONSISTENT", "CLAIM_CONFLICT", "EDIT_EVENTS_FLAGGED",
  "EDIT_DETECTOR_UNVALIDATED", "TIME_SCALE_ANOMALY", "UNCERTAINTY_UNCALIBRATED",
  "SYNTHETIC_DATA", "INTERNAL_ERROR",
]);
export type ReasonCode = z.infer<typeof ReasonCodeSchema>;

const nullableNumList = z.array(z.number().nullable());

export const TraceModelSchema = z.object({
  kind: TraceKindSchema,
  harmonic: z.number().int().default(1),
  step_s: z.number(),
  t0_utc: iso.nullable().default(null),
  t_s: z.array(z.number()),
  freq_hz: nullableNumList,
  sigma_hz: nullableNumList,
  quality: nullableNumList,
  valid: z.array(z.boolean()),
  raw_freq_hz: nullableNumList.nullable().default(null),
  snr_db: nullableNumList.nullable().default(null),
  data_kind: DataKindSchema.default("measured"),
  meta: z.record(z.unknown()).default({}),
}).passthrough();
export type TraceModel = z.infer<typeof TraceModelSchema>;

export const AudioInfoSchema = z.object({
  evidence_id: z.string().nullable().default(null),
  source_sha256: z.string().nullable().default(null),
  sample_rate_hz: z.number(),
  n_channels_original: z.number().int(),
  channel_used: z.string(),
  duration_s: z.number(),
  bit_depth: z.number().int().nullable().default(null),
  codec: z.string().default("PCM_WAV"),
  start_utc: iso.nullable().default(null),
  start_utc_uncertainty_ms: z.number().nullable().default(null),
  data_kind: DataKindSchema.default("measured"),
  transformations: z.array(z.string()).default([]),
}).passthrough();
export type AudioInfo = z.infer<typeof AudioInfoSchema>;

export const HarmonicQualitySchema = z.object({
  harmonic: z.number().int(),
  nominal_centre_hz: z.number(),
  snr_db_median: z.number().nullable().default(null),
  snr_db_p10: z.number().nullable().default(null),
  peak_sharpness_median: z.number().nullable().default(null),
  valid_fraction: z.number().default(0),
  tracking_continuity: z.number().default(0),
  freq0_std_hz: z.number().nullable().default(null),
  usable: z.boolean().default(false),
}).passthrough();
export type HarmonicQuality = z.infer<typeof HarmonicQualitySchema>;

export const QualityResultSchema = z.object({
  evidence_id: z.string().nullable().default(null),
  quality_class: QualityClassSchema,
  enf_detected: z.boolean(),
  usable_harmonics: z.array(z.number().int()).default([]),
  harmonic_quality: z.array(HarmonicQualitySchema).default([]),
  clipping_ratio: z.number().default(0),
  noise_floor_db: z.number().nullable().default(null),
  spectral_entropy_median: z.number().nullable().default(null),
  valid_window_fraction: z.number().default(0),
  harmonic_consistency_hz: z.number().nullable().default(null),
  reason_codes: z.array(ReasonCodeSchema).default([]),
  reasons: z.array(z.string()).default([]),
  ml_quality: z.record(z.unknown()).nullable().default(null),
  algorithm_version: z.string(),
  config_hash: z.string(),
}).passthrough();
export type QualityResult = z.infer<typeof QualityResultSchema>;

export const ExtractionResultSchema = z.object({
  analysis_id: z.string().nullable().default(null),
  evidence_id: z.string().nullable().default(null),
  audio: AudioInfoSchema,
  harmonic_traces: z.record(TraceModelSchema).default({}),
  fused: TraceModelSchema.nullable().default(null),
  fusion_weights: z.record(z.number()).default({}),
  fusion_method: z.string().nullable().default(null),
  disagreement_mask: z.array(z.boolean()).nullable().default(null),
  quality: QualityResultSchema,
  work_fs_hz: z.record(z.number()).default({}),
  config: z.record(z.unknown()).default({}),
  algorithm_version: z.string(),
  config_hash: z.string(),
  runtime_s: z.number().nullable().default(null),
}).passthrough();
export type ExtractionResult = z.infer<typeof ExtractionResultSchema>;

export const ReferenceGapSchema = z.object({
  start_utc: iso.nullable().default(null),
  end_utc: iso.nullable().default(null),
  start_s: z.number(),
  end_s: z.number(),
  reason: z.string(),
}).passthrough();
export type ReferenceGap = z.infer<typeof ReferenceGapSchema>;

export const ReferenceHealthSchema = z.object({
  n_blocks: z.number().int().default(0),
  n_samples: z.number().int().default(0),
  clip_ratio: z.number().default(0),
  peak_to_peak_counts: z.number().nullable().default(null),
  flatline_fraction: z.number().default(0),
  noise_rms_counts: z.number().nullable().default(null),
  estimator_disagreement_rms_mhz: z.number().nullable().default(null),
  fs_nominal_hz: z.number().nullable().default(null),
  fs_est_hz: z.number().nullable().default(null),
  clock_uncertainty_ms: z.number().nullable().default(null),
  time_mapping_method: z.string().nullable().default(null),
  gaps: z.array(ReferenceGapSchema).default([]),
  resets: z.number().int().default(0),
  passed: z.boolean().default(false),
  warnings: z.array(z.string()).default([]),
}).passthrough();
export type ReferenceHealth = z.infer<typeof ReferenceHealthSchema>;

export const ReferenceResultSchema = z.object({
  session_id: z.string(),
  device_id: z.string().nullable().default(null),
  source_kind: z.enum(["measured_raw", "prerecorded_trace", "synthetic"]),
  data_kind: DataKindSchema.default("measured"),
  calibration_id: z.string().nullable().default(null),
  trace: TraceModelSchema,
  trace_estimator_b: TraceModelSchema.nullable().default(null),
  health: ReferenceHealthSchema,
  config: z.record(z.unknown()).default({}),
  algorithm_version: z.string(),
  config_hash: z.string(),
  precision_claim: z.enum(["not_validated", "validated_against_trusted_reference"]).default("not_validated"),
}).passthrough();
export type ReferenceResult = z.infer<typeof ReferenceResultSchema>;

export const MatchCandidateSchema = z.object({
  rank: z.number().int(),
  lag_s: z.number(),
  start_utc: iso.nullable().default(null),
  end_utc: iso.nullable().default(null),
  correlation: z.number(),
  overlap_count: z.number().int(),
  valid_fraction: z.number(),
  p_value: z.number().nullable().default(null),
}).passthrough();
export type MatchCandidate = z.infer<typeof MatchCandidateSchema>;

export const CorrelationCurveSchema = z.object({
  lags_s: z.array(z.number()),
  rho: nullableNumList,
}).passthrough();
export type CorrelationCurve = z.infer<typeof CorrelationCurveSchema>;

export const MatchResultSchema = z.object({
  analysis_id: z.string().nullable().default(null),
  reference_session_id: z.string().nullable().default(null),
  searched: z.boolean(),
  search_start_utc: iso.nullable().default(null),
  search_end_utc: iso.nullable().default(null),
  n_lags_tested: z.number().int().default(0),
  candidates: z.array(MatchCandidateSchema).default([]),
  best_correlation: z.number().nullable().default(null),
  secondary_correlation: z.number().nullable().default(null),
  null_method: z.enum(["segment", "phase_randomized", "block_shuffle"]).nullable().default(null),
  null_replicates: z.number().int().default(0),
  null_scores: z.array(z.number()).default([]),
  empirical_p_value: z.number().nullable().default(null),
  p_value_unavailable_reason: z.string().nullable().default(null),
  candidate_interval_utc: z.tuple([iso, iso]).nullable().default(null),
  timestamp_uncertainty_ms: z.number().nullable().default(null),
  uncertainty_status: z.enum(["uncalibrated", "calibrated"]).default("uncalibrated"),
  uncertainty_components_ms: z.record(z.number()).default({}),
  correlation_curve: CorrelationCurveSchema.nullable().default(null),
  claimed_interval_utc: z.tuple([iso, iso]).nullable().default(null),
  claim_correlation: z.number().nullable().default(null),
  reference_coverage_fraction: z.number().nullable().default(null),
  limitations: z.array(z.string()).default([]),
  reason_codes: z.array(ReasonCodeSchema).default([]),
  config: z.record(z.unknown()).default({}),
  algorithm_version: z.string(),
  config_hash: z.string(),
  runtime_s: z.number().nullable().default(null),
}).passthrough();
export type MatchResult = z.infer<typeof MatchResultSchema>;

export const EditEventSchema = z.object({
  event_id: z.string(),
  time_start_s: z.number(),
  time_end_s: z.number(),
  utc_start: iso.nullable().default(null),
  utc_end: iso.nullable().default(null),
  detectors: z.array(z.enum(["frequency_jump", "cusum", "phase", "time_scale"])),
  score: z.number(),
  class_hint: z.enum(["cut_or_splice", "insertion", "speed_change", "unknown"]).default("unknown"),
  features: z.record(z.number()).default({}),
  review_status: z.enum(["candidate", "reviewed_confirmed", "reviewed_rejected"]).default("candidate"),
  note: z.string().default("Suspicious signal discontinuity; not proof of deliberate editing."),
}).passthrough();
export type EditEvent = z.infer<typeof EditEventSchema>;

export const EditSeriesSchema = z.object({
  t_s: z.array(z.number()),
  residual_z: nullableNumList,
  cusum_pos: nullableNumList,
  cusum_neg: nullableNumList,
  phase_residual_z: nullableNumList.nullable().default(null),
  phase_t_s: z.array(z.number()).nullable().default(null),
}).passthrough();
export type EditSeries = z.infer<typeof EditSeriesSchema>;

export const EditResultSchema = z.object({
  analysis_id: z.string().nullable().default(null),
  events: z.array(EditEventSchema).default([]),
  series: EditSeriesSchema.nullable().default(null),
  time_scale_estimate: z.number().nullable().default(null),
  time_scale_sigma: z.number().nullable().default(null),
  detector_validated: z.boolean().default(false),
  false_alarm_rate_per_min: z.number().nullable().default(null),
  limitations: z.array(z.string()).default([]),
  reason_codes: z.array(ReasonCodeSchema).default([]),
  config: z.record(z.unknown()).default({}),
  algorithm_version: z.string(),
  config_hash: z.string(),
}).passthrough();
export type EditResult = z.infer<typeof EditResultSchema>;

export const DataProvenanceSchema = z.object({
  audio: DataKindSchema.default("measured"),
  reference: DataKindSchema.default("measured"),
}).passthrough();
export type DataProvenance = z.infer<typeof DataProvenanceSchema>;

export const FinalResultSchema = z.object({
  analysis_id: z.string(),
  evidence_id: z.string(),
  status: StatusSchema,
  enf_detected: z.boolean().nullable().default(null),
  quality_class: QualityClassSchema.nullable().default(null),
  usable_harmonics_hz: z.array(z.number()).default([]),
  candidate_interval_utc: z.tuple([iso, iso]).nullable().default(null),
  correlation: z.number().nullable().default(null),
  empirical_p_value: z.number().nullable().default(null),
  timestamp_uncertainty_ms: z.number().nullable().default(null),
  edit_events: z.array(EditEventSchema).default([]),
  limitations: z.array(z.string()).default([]),
  algorithm_version: z.string(),
  timestamp_assessment: StatusSchema.nullable().default(null),
  reason_codes: z.array(ReasonCodeSchema).default([]),
  claimed_interval_utc: z.tuple([iso, iso]).nullable().default(null),
  uncertainty_status: z.enum(["uncalibrated", "calibrated"]).default("uncalibrated"),
  data_provenance: DataProvenanceSchema.default({ audio: "measured", reference: "measured" }),
  config_hash: z.string().default(""),
  created_utc: iso.nullable().default(null),
}).passthrough();
export type FinalResult = z.infer<typeof FinalResultSchema>;

export const ErrorBodySchema = z.object({
  code: z.string(),
  message: z.string(),
  details: z.record(z.unknown()).nullable().default(null),
}).passthrough();
export type ErrorBody = z.infer<typeof ErrorBodySchema>;

export const ErrorResponseSchema = z.object({ error: ErrorBodySchema }).passthrough();
export type ErrorResponse = z.infer<typeof ErrorResponseSchema>;

export const JobStatusSchema = z.object({
  analysis_id: z.string(),
  state: JobStateSchema,
  stage: z.string().nullable().default(null),
  progress: z.number().default(0),
  message: z.string().nullable().default(null),
  final_status: StatusSchema.nullable().default(null),
  updated_utc: iso.nullable().default(null),
}).passthrough();
export type JobStatus = z.infer<typeof JobStatusSchema>;

// ExamineRequest per CONTRACTS §4 (passthrough allows additive B6 fields).
export const ExamineRequestSchema = z.object({
  audio_path: z.string(),
  reference_source: z.string(),
  claimed_interval_utc: z.tuple([iso, iso]).nullable().optional(),
  evidence_id: z.string().nullable().optional(),
  extraction: z.record(z.unknown()).nullable().optional(),
  reference: z.record(z.unknown()).nullable().optional(),
  match: z.record(z.unknown()).nullable().optional(),
  edits: z.record(z.unknown()).nullable().optional(),
}).passthrough();
export type ExamineRequest = z.infer<typeof ExamineRequestSchema>;

export const DemoScenarioSchema = z.object({
  scenario_id: z.string(),
  title: z.string(),
  audio_path: z.string(),
  reference_source: z.string(),
  claimed_interval_utc: z.tuple([iso, iso]).nullable(),
  data_kind: z.enum(["synthetic", "measured"]),
  expected_status_hint: z.string().nullable(),
}).passthrough();
export type DemoScenario = z.infer<typeof DemoScenarioSchema>;

export const SpectrogramViewSchema = z.object({
  freqs_hz: z.array(z.number()),
  times_s: z.array(z.number()),
  mag_db: z.array(nullableNumList),
  harmonic: z.number().int().optional(),
  data_kind: z.string(),
}).passthrough();
export type SpectrogramView = z.infer<typeof SpectrogramViewSchema>;

export const UploadAudioResponseSchema = z.object({
  audio_path: z.string(),
  sha256: z.string(),
  size_bytes: z.number().int(),
  original_name: z.string(),
}).passthrough();
export type UploadAudioResponse = z.infer<typeof UploadAudioResponseSchema>;

// A take captured from the device microphone during a reference session.
export const CaptureStartSchema = z.object({ capturing: z.boolean() }).passthrough();
export const EspMicTakeSchema = UploadAudioResponseSchema.extend({
  sample_rate_hz: z.number(),
  duration_s: z.number(),
  blocks: z.number().int(),
  gaps: z.number().int(),
}).passthrough();
export type EspMicTake = z.infer<typeof EspMicTakeSchema>;

// --------------------------------------------------------------------------- platform (batch E5-F)
// Mirrors backend/app/schemas/platform.py. Result models are .passthrough().
export const EvidenceStatusSchema = z.enum(["received", "verified", "rejected", "archived"]);
export type EvidenceStatus = z.infer<typeof EvidenceStatusSchema>;

export const EvidenceManifestSchema = z.object({
  schema_version: z.string(),
  evidence_id: z.string(),
  original_filename: z.string(),
  original_path: z.string(),
  working_copy_path: z.string().nullable(),
  size_bytes: z.number(),
  sha256: z.string(),
  hash_algorithm: z.string(),
  codec: z.string().nullable(),
  sample_rate_hz: z.number().nullable(),
  n_channels: z.number().nullable(),
  duration_s: z.number().nullable(),
  bit_depth: z.number().nullable(),
  intake_utc: iso,
  source: z.string(),
  transfer_method: z.string(),
  recorder_device: z.string().nullable(),
  recording_start_utc: iso.nullable(),
  clock_uncertainty_ms: z.number().nullable(),
  environment: z.string().nullable(),
  source_distance_m: z.number().nullable(),
  consent_recorded: z.boolean(),
  consent_note: z.string().nullable(),
  data_kind: DataKindSchema,
  known_transformations: z.array(z.string()),
  status: EvidenceStatusSchema,
  notes: z.string().nullable(),
  duplicate_of: z.string().nullable(),
}).passthrough();
export type EvidenceManifest = z.infer<typeof EvidenceManifestSchema>;

export const EvidenceVerifySchema = z.object({
  ok: z.boolean(),
  sha256_expected: z.string(),
  sha256_actual: z.string(),
  checked_utc: iso.nullable(),
});
export type EvidenceVerify = z.infer<typeof EvidenceVerifySchema>;

export const AnalysisStateNameSchema = z.enum([
  "RECEIVED", "HASHED", "INSPECTED", "REJECTED_FILE", "QUALITY_CHECK", "INSUFFICIENT_SIGNAL",
  "EXTRACTED", "REFERENCE_SEARCH", "MATCH_EVALUATION", "EDIT_REVIEW", "REPORT_READY", "CLOSED",
  "TECHNICAL_FAILURE",
]);
export type AnalysisStateName = z.infer<typeof AnalysisStateNameSchema>;

export const StateTransitionSchema = z.object({
  analysis_id: z.string(),
  from_state: AnalysisStateNameSchema.nullable(),
  to_state: AnalysisStateNameSchema,
  at_utc: iso,
  tool: z.string().nullable(),
  duration_ms: z.number().nullable(),
  ok: z.boolean(),
  message: z.string().nullable(),
});
export type StateTransition = z.infer<typeof StateTransitionSchema>;

export const AnalysisRunSchema = z.object({
  analysis_id: z.string(),
  evidence_id: z.string().nullable(),
  reference_source: z.string().nullable(),
  claimed_interval_utc: z.tuple([iso, iso]).nullable(),
  state: AnalysisStateNameSchema,
  final_status: StatusSchema.nullable(),
  created_utc: iso,
  updated_utc: iso,
  algorithm_version: z.string(),
  config_hash: z.string().nullable(),
  error: z.string().nullable(),
  executor: z.enum(["science_examiner", "agent"]),
  transitions: z.array(StateTransitionSchema),
}).passthrough();
export type AnalysisRun = z.infer<typeof AnalysisRunSchema>;

export const AnalysisStartRequestSchema = z.object({
  evidence_id: z.string(),
  reference_source: z.string(),
  claimed_interval_utc: z.tuple([iso, iso]).nullable().optional(),
  extraction: z.record(z.unknown()).nullable().optional(),
});
export type AnalysisStartRequest = z.infer<typeof AnalysisStartRequestSchema>;

export const ReferenceSessionInfoSchema = z.object({
  session_id: z.string(),
  device_id: z.string().nullable(),
  source_kind: z.enum(["measured_raw", "prerecorded_trace", "synthetic"]),
  data_kind: DataKindSchema,
  start_utc: iso.nullable(),
  end_utc: iso.nullable(),
  n_blocks: z.number(),
  n_samples: z.number(),
  n_gaps: z.number(),
  fs_nominal_hz: z.number().nullable(),
  clock_sync_source: z.string().nullable(),
  clock_uncertainty_ms: z.number().nullable(),
  status: z.enum(["active", "closed", "aborted"]),
  path: z.string(),
  calibration_id: z.string().nullable(),
  created_utc: iso.nullable(),
}).passthrough();
export type ReferenceSessionInfo = z.infer<typeof ReferenceSessionInfoSchema>;

export const DeviceStatusSchema = z.object({
  device_id: z.string(),
  connected: z.boolean(),
  data_kind: DataKindSchema,
  last_seen_utc: iso.nullable(),
  firmware_version: z.string().nullable(),
  uptime_s: z.number().nullable(),
  blocks_received: z.number(),
  blocks_dropped: z.number(),
  crc_errors: z.number(),
  last_sequence: z.number().nullable(),
  fs_nominal_hz: z.number().nullable(),
  fs_est_hz: z.number().nullable(),
}).passthrough();
export type DeviceStatus = z.infer<typeof DeviceStatusSchema>;

export const ReferenceStatusSchema = z.object({
  device: DeviceStatusSchema.nullable(),
  active_session: ReferenceSessionInfoSchema.nullable(),
  healthy: z.boolean(),
  warnings: z.array(z.string()),
  data_kind: DataKindSchema,
}).passthrough();
export type ReferenceStatus = z.infer<typeof ReferenceStatusSchema>;

export const ReferenceLatestSchema = z.object({
  session_id: z.string().nullable(),
  timestamp_utc: iso.nullable(),
  frequency_hz: z.number().nullable(),
  quality: z.number().nullable(),
  gap_flag: z.boolean(),
  data_kind: DataKindSchema,
  note: z.string().nullable(),
}).passthrough();
export type ReferenceLatest = z.infer<typeof ReferenceLatestSchema>;

export const SerialPortSchema = z.object({ device: z.string(), description: z.string() });
export type SerialPort = z.infer<typeof SerialPortSchema>;

export const ReportDocumentSchema = z.object({
  report_id: z.string(),
  analysis_id: z.string(),
  evidence_id: z.string().nullable(),
  language: z.enum(["en", "ne"]),
  created_utc: iso,
  status: StatusSchema,
  timestamp_assessment: StatusSchema.nullable(),
  headline: z.string(),
  summary_sentences: z.array(z.string()),
  key_numbers: z.record(z.string()),
  quality_lines: z.array(z.string()),
  match_lines: z.array(z.string()),
  edit_lines: z.array(z.string()),
  limitations: z.array(z.string()),
  reason_codes: z.array(ReasonCodeSchema),
  provenance: z.record(z.string()),
  hashes: z.record(z.string()),
  algorithm_version: z.string(),
  template_version: z.string(),
  generated_by: z.enum(["deterministic_template", "llm_explained"]),
  text_markdown: z.string(),
}).passthrough();
export type ReportDocument = z.infer<typeof ReportDocumentSchema>;

export const ReportManifestSchema = z.object({
  analysis_id: z.string(),
  created_utc: iso,
  artifacts: z.array(z.object({
    analysis_id: z.string(), name: z.string(), relative_path: z.string(),
    sha256: z.string(), size_bytes: z.number(), artifact_type: z.string(),
    created_utc: iso.nullable(),
  }).passthrough()),
  manifest_sha256: z.string(),
}).passthrough();
export type ReportManifest = z.infer<typeof ReportManifestSchema>;

export const ModelInfoSchema = z.object({
  name: z.string(),
  kind: z.enum(["quality", "edit"]),
  sha256: z.string(),
  hash_ok: z.boolean(),
  trained_on_data_kinds: z.array(z.string()),
  model_version: z.string(),
  advisory: z.boolean(),
  card_path: z.string().nullable(),
  notes: z.array(z.string()),
}).passthrough();
export type ModelInfo = z.infer<typeof ModelInfoSchema>;

export const HealthSchema = z.object({
  status: z.string(),
  algorithm_version: z.string(),
  synthetic_demo_available: z.boolean(),
  database: z.enum(["ok", "unavailable"]),
  evidence_count: z.number(),
}).passthrough();
export type Health = z.infer<typeof HealthSchema>;
