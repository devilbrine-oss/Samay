// Single typed API client. Zod-validated; nested ErrorResponse; mock-aware.
import type { z } from "zod";
import {
  AnalysisRunSchema, DemoScenarioSchema, EditResultSchema, ErrorResponseSchema,
  EvidenceManifestSchema, EvidenceVerifySchema, ExtractionResultSchema,
  FinalResultSchema, JobStatusSchema, MatchResultSchema, ModelInfoSchema, QualityResultSchema,
  ReferenceLatestSchema, ReferenceResultSchema, ReferenceSessionInfoSchema,
  ReferenceStatusSchema, ReportDocumentSchema, ReportManifestSchema, SerialPortSchema,
  SpectrogramViewSchema, UploadAudioResponseSchema, CaptureStartSchema, EspMicTakeSchema,
  type AnalysisRun, type AnalysisStartRequest, type DemoScenario, type EditResult,
  type EvidenceManifest, type EvidenceVerify, type ExamineRequest, type ExtractionResult,
  type FinalResult, type JobStatus, type MatchResult, type ModelInfo, type QualityResult,
  type ReferenceLatest, type ReferenceResult, type ReferenceSessionInfo, type ReferenceStatus,
  type ReportDocument, type ReportManifest, type SerialPort, type SpectrogramView,
  type UploadAudioResponse, type EspMicTake,
} from "@/lib/schemas";
import * as mocks from "@/lib/mocks";

export const API_BASE = process.env.NEXT_PUBLIC_API_BASE ?? "http://localhost:8000";
export const BACKEND_MODE: "standalone" | "integrated" =
  process.env.NEXT_PUBLIC_BACKEND_MODE === "integrated" ? "integrated" : "standalone";
export const USE_MOCKS = (process.env.NEXT_PUBLIC_USE_MOCKS ?? "0") === "1";

export class ApiError extends Error {
  status: number;
  code: string;
  details: unknown;
  constructor(status: number, code: string, message: string, details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details ?? null;
  }
}

function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const t = setTimeout(resolve, ms);
    signal?.addEventListener("abort", () => {
      clearTimeout(t);
      reject(new DOMException("Aborted", "AbortError"));
    });
  });
}

export async function request<T>(
  path: string,
  schema: z.ZodType<T, z.ZodTypeDef, unknown>,
  init?: RequestInit,
): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      ...init,
      headers: { Accept: "application/json", ...(init?.headers ?? {}) },
    });
  } catch (e) {
    throw new ApiError(0, "NETWORK", e instanceof Error ? e.message : "network error");
  }
  const text = await res.text();
  let body: unknown = null;
  try {
    body = text.length ? JSON.parse(text) : null;
  } catch {
    body = null;
  }
  if (!res.ok) {
    const parsed = ErrorResponseSchema.safeParse(body);
    if (parsed.success) {
      const e = parsed.data.error;
      throw new ApiError(res.status, e.code, e.message, e.details);
    }
    throw new ApiError(res.status, "HTTP_ERROR", `HTTP ${res.status}`);
  }
  const result = schema.safeParse(body);
  if (!result.success) {
    console.error("[SAMAY] schema mismatch", path, result.error.issues);
    throw new ApiError(res.status, "SCHEMA_MISMATCH", `Response did not match schema for ${path}`, result.error.issues);
  }
  return result.data;
}

// Partial results: 404 / RESULT_NOT_READY -> null (pages show skeletons).
export async function tryGet<T>(fn: () => Promise<T>): Promise<T | null> {
  try {
    return await fn();
  } catch (e) {
    if (e instanceof ApiError && (e.code === "RESULT_NOT_READY" || e.status === 404)) return null;
    throw e;
  }
}

export async function getFinal(id: string, signal?: AbortSignal): Promise<FinalResult> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockFinal(id); }
  return request(`/api/analysis/${id}/final`, FinalResultSchema, { signal });
}
export async function getQuality(id: string, signal?: AbortSignal): Promise<QualityResult> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockQuality(); }
  return request(`/api/analysis/${id}/quality`, QualityResultSchema, { signal });
}
export async function getTrace(id: string, signal?: AbortSignal): Promise<ExtractionResult> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockExtraction(); }
  return request(`/api/analysis/${id}/trace`, ExtractionResultSchema, { signal });
}
export async function getMatch(id: string, signal?: AbortSignal): Promise<MatchResult> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockMatch(); }
  return request(`/api/analysis/${id}/match`, MatchResultSchema, { signal });
}
export async function getEdits(id: string, signal?: AbortSignal): Promise<EditResult> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockEdits(); }
  return request(`/api/analysis/${id}/edits`, EditResultSchema, { signal });
}
export async function getSpectrogram(id: string, harmonic: number, signal?: AbortSignal): Promise<SpectrogramView> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockSpectrogram(harmonic); }
  return request(`/api/analysis/${id}/spectrogram?harmonic=${harmonic}`, SpectrogramViewSchema, { signal });
}
export async function getReferenceTrace(
  sessionId: string, start?: string, end?: string, signal?: AbortSignal,
): Promise<ReferenceResult> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockReference(); }
  const q = new URLSearchParams();
  if (start) q.set("start", start);
  if (end) q.set("end", end);
  const qs = q.toString();
  return request(`/api/reference/${sessionId}/trace${qs ? `?${qs}` : ""}`, ReferenceResultSchema, { signal });
}
export async function getJob(id: string, signal?: AbortSignal): Promise<JobStatus> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockJob(id); }
  return request(`/api/science/jobs/${id}`, JobStatusSchema, { signal });
}
export async function listScenarios(signal?: AbortSignal): Promise<DemoScenario[]> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockScenarios(); }
  return request(`/api/science/demo-scenarios`, DemoScenarioSchema.array(), { signal });
}

export async function startExamination(req: ExamineRequest, signal?: AbortSignal): Promise<JobStatus> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockJob("AN-PLACEHOLDER", "running"); }
  if (BACKEND_MODE === "integrated") {
    // Integrated mode runs the examiner over an INGESTED evidence id, never a path.
    if (!req.evidence_id) {
      throw new ApiError(400, "EVIDENCE_REQUIRED", "integrated mode needs an ingested evidence id");
    }
    const body: AnalysisStartRequest = {
      evidence_id: req.evidence_id,
      reference_source: req.reference_source,
      claimed_interval_utc: req.claimed_interval_utc ?? null,
    };
    return request(`/api/analysis/start`, JobStatusSchema, {
      method: "POST",
      headers: mutationHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(body),
      signal,
    });
  }
  return request(`/api/science/examine`, JobStatusSchema, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(req),
    signal,
  });
}

export function uploadAudio(file: File, onProgress?: (fraction: number) => void): Promise<UploadAudioResponse> {
  if (USE_MOCKS) {
    return mocks.mockDelay().then(() => {
      onProgress?.(1);
      return mocks.mockUpload(file.name, file.size);
    });
  }
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}/api/science/upload-audio`);
    xhr.upload.onprogress = (ev): void => {
      if (ev.lengthComputable) onProgress?.(ev.loaded / ev.total);
    };
    xhr.onload = (): void => {
      let body: unknown = null;
      try { body = JSON.parse(xhr.responseText); } catch { body = null; }
      if (xhr.status >= 200 && xhr.status < 300) {
        const parsed = UploadAudioResponseSchema.safeParse(body);
        if (parsed.success) resolve(parsed.data);
        else reject(new ApiError(xhr.status, "SCHEMA_MISMATCH", "upload response mismatch", parsed.error.issues));
      } else {
        const err = ErrorResponseSchema.safeParse(body);
        reject(new ApiError(xhr.status, err.success ? err.data.error.code : "HTTP_ERROR",
          err.success ? err.data.error.message : `HTTP ${xhr.status}`));
      }
    };
    xhr.onerror = (): void => reject(new ApiError(0, "NETWORK", "upload failed"));
    const form = new FormData();
    form.append("file", file);
    xhr.send(form);
  });
}

export async function pollJob(
  id: string,
  opts: { onUpdate?: (j: JobStatus) => void; signal?: AbortSignal; intervalMs?: number } = {},
): Promise<JobStatus> {
  const { onUpdate, signal, intervalMs = 800 } = opts;
  for (;;) {
    const job = await getJob(id, signal);
    onUpdate?.(job);
    if (job.state === "completed" || job.state === "inconclusive" || job.state === "failed") return job;
    await sleep(intervalMs, signal);
  }
}

export function audioUrl(id: string): string {
  if (USE_MOCKS) return mocks.mockAudioUrl();
  return `${API_BASE}/api/analysis/${id}/audio`;
}

// --------------------------------------------------------------------------- platform (batch E5-F)
export const API_TOKEN = process.env.NEXT_PUBLIC_API_TOKEN ?? "";

function mutationHeaders(extra: Record<string, string> = {}): Record<string, string> {
  return { ...(API_TOKEN ? { "X-Samay-Token": API_TOKEN } : {}), ...extra };
}

export type EvidenceUploadFields = {
  consent_recorded: boolean;
  consent_note?: string;
  recording_start_utc?: string; // ISO with Z (converted by the caller)
  clock_uncertainty_ms?: number;
  recorder_device?: string;
  environment?: string;
  source_distance_m?: number;
  notes?: string;
};

export function uploadEvidence(
  file: File,
  fields: EvidenceUploadFields,
  onProgress?: (fraction: number) => void,
): Promise<EvidenceManifest> {
  if (!fields.consent_recorded) {
    return Promise.reject(new ApiError(400, "CONSENT_REQUIRED", "consent is required to analyse audio"));
  }
  if (USE_MOCKS) {
    return mocks.mockDelay().then(() => {
      onProgress?.(1);
      return mocks.mockEvidence()[0];
    });
  }
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}/api/evidence/upload`);
    for (const [key, value] of Object.entries(mutationHeaders())) xhr.setRequestHeader(key, value);
    xhr.upload.onprogress = (ev): void => {
      if (ev.lengthComputable) onProgress?.(ev.loaded / ev.total);
    };
    xhr.onload = (): void => {
      let body: unknown = null;
      try { body = JSON.parse(xhr.responseText); } catch { body = null; }
      if (xhr.status >= 200 && xhr.status < 300) {
        const parsed = EvidenceManifestSchema.safeParse(body);
        if (parsed.success) resolve(parsed.data);
        else reject(new ApiError(xhr.status, "SCHEMA_MISMATCH", "evidence manifest mismatch", parsed.error.issues));
      } else {
        const err = ErrorResponseSchema.safeParse(body);
        reject(new ApiError(xhr.status, err.success ? err.data.error.code : "HTTP_ERROR",
          err.success ? err.data.error.message : `HTTP ${xhr.status}`));
      }
    };
    xhr.onerror = (): void => reject(new ApiError(0, "NETWORK", "upload failed"));
    const form = new FormData();
    form.append("file", file);
    form.append("consent_recorded", fields.consent_recorded ? "true" : "false");
    if (fields.consent_note) form.append("consent_note", fields.consent_note);
    if (fields.recording_start_utc) form.append("recording_start_utc", fields.recording_start_utc);
    if (fields.clock_uncertainty_ms !== undefined) form.append("clock_uncertainty_ms", String(fields.clock_uncertainty_ms));
    if (fields.recorder_device) form.append("recorder_device", fields.recorder_device);
    if (fields.environment) form.append("environment", fields.environment);
    if (fields.source_distance_m !== undefined) form.append("source_distance_m", String(fields.source_distance_m));
    if (fields.notes) form.append("notes", fields.notes);
    xhr.send(form);
  });
}

export async function listEvidence(limit = 50, offset = 0, signal?: AbortSignal): Promise<EvidenceManifest[]> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockEvidence(); }
  return request(`/api/evidence?limit=${limit}&offset=${offset}`, EvidenceManifestSchema.array(), { signal });
}
export async function getEvidence(id: string, signal?: AbortSignal): Promise<EvidenceManifest> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockEvidence()[0]; }
  return request(`/api/evidence/${id}`, EvidenceManifestSchema, { signal });
}
export async function verifyEvidence(id: string): Promise<EvidenceVerify> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockVerify(); }
  return request(`/api/evidence/${id}/verify`, EvidenceVerifySchema, { method: "POST", headers: mutationHeaders() });
}
export async function getRun(id: string, signal?: AbortSignal): Promise<AnalysisRun> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockRun(id); }
  return request(`/api/analysis/${id}`, AnalysisRunSchema, { signal });
}
export async function listRuns(limit = 20, signal?: AbortSignal): Promise<AnalysisRun[]> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockRuns(); }
  return request(`/api/analysis?limit=${limit}`, AnalysisRunSchema.array(), { signal });
}
export async function startAnalysis(req: AnalysisStartRequest): Promise<JobStatus> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockJob("AN-PLACEHOLDER", "running"); }
  return request(`/api/analysis/start`, JobStatusSchema, {
    method: "POST", headers: mutationHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(req),
  });
}
export async function getReport(id: string, lang: "en" | "ne" = "en", signal?: AbortSignal): Promise<ReportDocument> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockReport(id, lang); }
  return request(`/api/reports/${id}?lang=${lang}`, ReportDocumentSchema, { signal });
}
export async function getReportManifest(id: string, signal?: AbortSignal): Promise<ReportManifest> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockReportManifest(id); }
  return request(`/api/reports/${id}/manifest`, ReportManifestSchema, { signal });
}
export function reportDownloadUrl(id: string, lang: "en" | "ne", fmt: "md" | "json"): string {
  if (USE_MOCKS) return "#";
  return `${API_BASE}/api/reports/${id}/download?lang=${lang}&format=${fmt}`;
}
export async function getReferenceStatus(signal?: AbortSignal): Promise<ReferenceStatus> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockReferenceStatus(); }
  return request(`/api/reference/status`, ReferenceStatusSchema, { signal });
}
export async function getReferenceLatest(signal?: AbortSignal): Promise<ReferenceLatest> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockReferenceLatest(); }
  return request(`/api/reference/latest`, ReferenceLatestSchema, { signal });
}
export async function listReferenceSessions(signal?: AbortSignal): Promise<ReferenceSessionInfo[]> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockSessions(); }
  return request(`/api/reference/sessions`, ReferenceSessionInfoSchema.array(), { signal });
}
export async function startSimulator(body: { duration_s: number; speedup: number; seed?: number }): Promise<ReferenceSessionInfo> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockSessions()[0]; }
  return request(`/api/reference/simulator/start`, ReferenceSessionInfoSchema, {
    method: "POST", headers: mutationHeaders({ "Content-Type": "application/json" }), body: JSON.stringify(body),
  });
}
export async function stopSimulator(): Promise<ReferenceSessionInfo> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockSessions()[0]; }
  return request(`/api/reference/simulator/stop`, ReferenceSessionInfoSchema, { method: "POST", headers: mutationHeaders() });
}
export async function listSerialPorts(): Promise<SerialPort[]> {
  if (USE_MOCKS) { await mocks.mockDelay(); return [{ device: "COM3", description: "USB-SERIAL CH340 (placeholder)" }]; }
  return request(`/api/reference/serial/ports`, SerialPortSchema.array(), { method: "POST", headers: mutationHeaders() });
}
export async function startSerial(body: { port: string; baud?: number }): Promise<ReferenceSessionInfo> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockSessions()[0]; }
  return request(`/api/reference/serial/start`, ReferenceSessionInfoSchema, {
    method: "POST", headers: mutationHeaders({ "Content-Type": "application/json" }), body: JSON.stringify(body),
  });
}
// Live microphone: the device's audio frames arrive only while a session runs.
export async function startEspCapture(): Promise<void> {
  if (USE_MOCKS) { await mocks.mockDelay(); return; }
  await request(`/api/reference/audio/start`, CaptureStartSchema, {
    method: "POST", headers: mutationHeaders(),
  });
}
export async function stopEspCapture(): Promise<EspMicTake> {
  if (USE_MOCKS) {
    await mocks.mockDelay();
    throw new ApiError(422, "AUDIO_EMPTY", "the device sent no audio frames");
  }
  return request(`/api/reference/audio/stop`, EspMicTakeSchema, {
    method: "POST", headers: mutationHeaders(),
  });
}
export async function startTcp(body: { host: string; port: number }): Promise<ReferenceSessionInfo> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockSessions()[0]; }
  return request(`/api/reference/tcp/start`, ReferenceSessionInfoSchema, {
    method: "POST", headers: mutationHeaders({ "Content-Type": "application/json" }), body: JSON.stringify(body),
  });
}
export async function stopReference(): Promise<ReferenceSessionInfo | null> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockSessions()[0]; }
  return request(`/api/reference/stop`, ReferenceSessionInfoSchema.nullable(), {
    method: "POST", headers: mutationHeaders(),
  });
}

export async function listModels(signal?: AbortSignal): Promise<ModelInfo[]> {
  if (USE_MOCKS) { await mocks.mockDelay(); return mocks.mockModels(); }
  return request(`/api/science/models`, ModelInfoSchema.array(), { signal });
}

/** UTC datetime-local value -> ISO string with `Z` (the API rejects naive datetimes). */
export function toIsoUtc(localDateTime: string): string {
  if (!localDateTime) return "";
  const value = new Date(`${localDateTime}Z`);
  return Number.isNaN(value.getTime()) ? "" : value.toISOString();
}
