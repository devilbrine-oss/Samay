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
