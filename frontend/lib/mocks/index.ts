// Mock entry points used by lib/api.ts when NEXT_PUBLIC_USE_MOCKS=1.
import type {
  DemoScenario, EditResult, ExtractionResult, FinalResult, JobState, JobStatus,
  MatchResult, QualityResult, ReferenceResult, SpectrogramView, Status, UploadAudioResponse,
} from "@/lib/schemas";
import { StatusSchema } from "@/lib/schemas";
import * as g from "@/lib/mocks/generators";

export function mockDelay(ms = 300): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

export function selectedStatus(): Status {
  if (typeof window !== "undefined") {
    const q = new URLSearchParams(window.location.search).get("mock");
    const parsed = StatusSchema.safeParse(q);
    if (parsed.success) return parsed.data;
  }
  return "CONSISTENT_WITH_CLAIMED_INTERVAL";
}

export const mockFinal = (id: string): FinalResult => g.finalResult(selectedStatus(), id);
export const mockQuality = (): QualityResult => g.qualityResult();
export const mockExtraction = (): ExtractionResult => g.extractionResult();
export const mockMatch = (): MatchResult => g.matchResult();
export const mockEdits = (): EditResult => g.editResult();
export const mockReference = (): ReferenceResult => g.referenceResult();
export const mockSpectrogram = (harmonic: number): SpectrogramView => g.spectrogramView(harmonic);
export const mockJob = (id: string, state: JobState = "completed"): JobStatus => g.jobStatus(id, state);
export const mockAudioUrl = (): string => g.mockAudioDataUri();

export function mockScenarios(): DemoScenario[] {
  return [
    {
      scenario_id: "A", title: "Clean recording, correct claim",
      audio_path: "datasets/synthetic/A/audio.wav", reference_source: "datasets/synthetic/A/reference.csv",
      claimed_interval_utc: ["2026-01-01T00:00:00.000Z", "2026-01-01T00:10:00.000Z"],
      data_kind: "synthetic", expected_status_hint: "CONSISTENT_WITH_CLAIMED_INTERVAL",
    },
    {
      scenario_id: "B", title: "Wrong claimed interval",
      audio_path: "datasets/synthetic/B/audio.wav", reference_source: "datasets/synthetic/B/reference.csv",
      claimed_interval_utc: ["2026-01-01T02:00:00.000Z", "2026-01-01T02:10:00.000Z"],
      data_kind: "synthetic", expected_status_hint: "INCONSISTENT_WITH_CLAIMED_INTERVAL",
    },
    {
      scenario_id: "C", title: "Spliced recording",
      audio_path: "datasets/synthetic/C/audio.wav", reference_source: "datasets/synthetic/C/reference.csv",
      claimed_interval_utc: null, data_kind: "synthetic", expected_status_hint: "EDIT_INDICATORS",
    },
  ];
}

export function mockUpload(name: string, size: number): UploadAudioResponse {
  return { audio_path: `datasets/uploads/placeholder-${name}`, sha256: "0".repeat(64), size_bytes: size, original_name: name };
}

// --------------------------------------------------------------------------- platform (batch E5-F)
import type {
  AnalysisRun, EvidenceManifest, EvidenceVerify, ModelInfo, ReferenceLatest,
  ReferenceSessionInfo, ReferenceStatus, ReportDocument, ReportManifest, StateTransition,
} from "@/lib/schemas";

const T0 = "2026-11-10T10:07:00.000Z";
const T1 = "2026-11-10T10:17:00.000Z";
const STATES: StateTransition["to_state"][] = [
  "RECEIVED", "HASHED", "INSPECTED", "QUALITY_CHECK", "EXTRACTED",
  "REFERENCE_SEARCH", "MATCH_EVALUATION", "EDIT_REVIEW", "REPORT_READY", "CLOSED",
];

export function mockEvidence(): EvidenceManifest[] {
  return [
    {
      schema_version: "1.1", evidence_id: "EV-20261110-100000", original_filename: "scenario-A.wav",
      original_path: "evidence/EV-20261110-100000/original/scenario-A.wav",
      working_copy_path: "evidence/EV-20261110-100000/working.wav", size_bytes: 1600044,
      sha256: "a".repeat(64), hash_algorithm: "SHA-256", codec: "PCM_16", sample_rate_hz: 8000,
      n_channels: 1, duration_s: 300, bit_depth: 16, intake_utc: T0, source: "synthetic_demo",
      transfer_method: "local_copy", recorder_device: null, recording_start_utc: T0,
      clock_uncertainty_ms: 50, environment: null, source_distance_m: null,
      consent_recorded: true, consent_note: "synthetic demo audio", data_kind: "synthetic",
      known_transformations: [], status: "received", notes: "scenario:A synthetic demo audio",
      duplicate_of: null,
    },
    {
      schema_version: "1.1", evidence_id: "EV-20261110-100001", original_filename: "scenario-D.wav",
      original_path: "evidence/EV-20261110-100001/original/scenario-D.wav",
      working_copy_path: null, size_bytes: 800000, sha256: "b".repeat(64),
      hash_algorithm: "SHA-256", codec: "PCM_16", sample_rate_hz: 8000, n_channels: 1,
      duration_s: 120, bit_depth: 16, intake_utc: T0, source: "synthetic_demo",
      transfer_method: "local_copy", recorder_device: null, recording_start_utc: null,
      clock_uncertainty_ms: null, environment: null, source_distance_m: null,
      consent_recorded: true, consent_note: "synthetic demo audio", data_kind: "synthetic",
      known_transformations: [], status: "received", notes: "scenario:D synthetic demo audio",
      duplicate_of: null,
    },
  ];
}

export const mockVerify = (): EvidenceVerify => ({
  ok: true, sha256_expected: "a".repeat(64), sha256_actual: "a".repeat(64), checked_utc: T0,
});

export function mockRun(id: string): AnalysisRun {
  return {
    analysis_id: id, evidence_id: "EV-20261110-100000", reference_source: "REF-SYNTH",
    claimed_interval_utc: [T0, T1], state: "CLOSED", final_status: selectedStatus(),
    created_utc: T0, updated_utc: T1, algorithm_version: "ENF-1.0.0", config_hash: "deadbeef",
    error: null, executor: "science_examiner",
    transitions: STATES.map((to_state, index) => ({
      analysis_id: id, from_state: index === 0 ? null : STATES[index - 1], to_state,
      at_utc: T0, tool: "placeholder", duration_ms: null, ok: true, message: null,
    })),
  };
}

export const mockRuns = (): AnalysisRun[] => [mockRun("AN-20261110-101500")];

export function mockReport(id: string, lang: "en" | "ne"): ReportDocument {
  return {
    report_id: id, analysis_id: id, evidence_id: "EV-20261110-100000", language: lang,
    created_utc: T1, status: selectedStatus(), timestamp_assessment: selectedStatus(),
    headline: lang === "en" ? "Consistent with the claimed interval" : "दावी गरिएको अवधिसँग मेल खान्छ",
    summary_sentences: [lang === "en"
      ? "The extracted ENF pattern is consistent with the claimed recording interval."
      : "निकालिएको ENF ढाँचा दावी गरिएको रेकर्डिङ अवधिसँग मेल खान्छ।"],
    key_numbers: { [lang === "en" ? "Best correlation" : "उत्तम सहसम्बन्ध"]: "0.912" },
    quality_lines: ["Harmonic 2: SNR 12.0 dB, valid 91 %, usable"],
    match_lines: ["#1: lag -3.0 s, ρ = 0.912, overlap 600, valid 93 %"],
    edit_lines: ["No flagged discontinuities. This does not prove the recording is unedited."],
    limitations: ["Uncertainty budget is uncalibrated.", "Edit detectors are unvalidated."],
    reason_codes: [], provenance: { audio_data_kind: "synthetic", reference_data_kind: "synthetic",
      watermark: lang === "en" ? "SYNTHETIC DATA — pipeline demonstration, not a SAMAY measurement"
        : "सिंथेटिक डाटा — पाइपलाइन प्रदर्शन, SAMAY मापन होइन" },
    hashes: { evidence_sha256: "a".repeat(64), algorithm_version: "ENF-1.0.0" },
    algorithm_version: "ENF-1.0.0", template_version: "1.0",
    generated_by: "deterministic_template", text_markdown: "# SAMAY ENF Analysis Report\n",
  };
}

export const mockReportManifest = (id: string): ReportManifest => ({
  analysis_id: id, created_utc: T1, manifest_sha256: "c".repeat(64),
  artifacts: ["report_en", "report_ne"].map((name) => ({
    analysis_id: id, name, relative_path: `results/${id}/${name}.json`,
    sha256: "d".repeat(64), size_bytes: 2048, artifact_type: "json", created_utc: T1,
  })),
});

export const mockSessions = (): ReferenceSessionInfo[] => [{
  session_id: "REF-20261110-100000", device_id: "SAMAY-SIM", source_kind: "synthetic",
  data_kind: "synthetic", start_utc: T0, end_utc: T1, n_blocks: 1200, n_samples: 1200000,
  n_gaps: 0, fs_nominal_hz: 2000, clock_sync_source: "simulated", clock_uncertainty_ms: 50,
  status: "closed", path: "reference/REF-20261110-100000", calibration_id: "SIM-NONE",
  created_utc: T0,
}];

export const mockReferenceStatus = (): ReferenceStatus => ({
  device: {
    device_id: "SAMAY-SIM", connected: true, data_kind: "synthetic", last_seen_utc: T0,
    firmware_version: "0.1-sim", uptime_s: 12, blocks_received: 1200, blocks_dropped: 0,
    crc_errors: 0, last_sequence: 1199, fs_nominal_hz: 2000, fs_est_hz: 2000.2,
  },
  active_session: null, healthy: true,
  warnings: ["SIMULATED DEVICE — not a measurement"], data_kind: "synthetic",
});

export const mockReferenceLatest = (): ReferenceLatest => ({
  session_id: null, timestamp_utc: null, frequency_hz: null, quality: null, gap_flag: false,
  data_kind: "synthetic", note: "no active session",
});

export const mockModels = (): ModelInfo[] => [{
  name: "quality_demo", kind: "quality", sha256: "e".repeat(64), hash_ok: true,
  trained_on_data_kinds: ["synthetic"], model_version: "quality-1", advisory: true,
  card_path: "models/quality_demo.card.json",
  notes: ["Trained on synthetic data only: pipeline demonstration, not real-world performance"],
}];
