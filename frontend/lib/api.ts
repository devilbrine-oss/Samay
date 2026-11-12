// Single typed API client. Zod-validated; nested ErrorResponse; mock-aware.
import type { z } from "zod";
import {
  DemoScenarioSchema, EditResultSchema, ErrorResponseSchema, ExtractionResultSchema,
  FinalResultSchema, JobStatusSchema, MatchResultSchema, QualityResultSchema,
  ReferenceResultSchema, SpectrogramViewSchema, UploadAudioResponseSchema,
  type DemoScenario, type EditResult, type ExamineRequest, type ExtractionResult,
  type FinalResult, type JobStatus, type MatchResult, type QualityResult,
  type ReferenceResult, type SpectrogramView, type UploadAudioResponse,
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
  const path = BACKEND_MODE === "integrated" ? "/api/analysis/start" : "/api/science/examine";
  return request(path, JobStatusSchema, {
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
