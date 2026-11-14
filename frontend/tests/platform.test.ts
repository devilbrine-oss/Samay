import { describe, expect, it, vi } from "vitest";
import * as mocks from "@/lib/mocks";
import { toIsoUtc } from "@/lib/api";
import type { ExamineRequest } from "@/lib/schemas";
import {
  AnalysisRunSchema, EvidenceManifestSchema, EvidenceVerifySchema, ModelInfoSchema,
  ReferenceLatestSchema, ReferenceSessionInfoSchema, ReferenceStatusSchema,
  ReportDocumentSchema, ReportManifestSchema, SerialPortSchema,
} from "@/lib/schemas";

describe("platform mock payloads satisfy the zod contracts", () => {
  it("evidence list + verify", () => {
    const items = mocks.mockEvidence();
    expect(items).toHaveLength(2);
    for (const item of items) {
      expect(EvidenceManifestSchema.parse(item).evidence_id).toBe(item.evidence_id);
      expect(item.data_kind).toBe("synthetic");
    }
    expect(EvidenceVerifySchema.parse(mocks.mockVerify()).ok).toBe(true);
  });

  it("runs carry a full transition list", () => {
    const run = AnalysisRunSchema.parse(mocks.mockRun("AN-20261110-101500"));
    expect(run.transitions.length).toBeGreaterThanOrEqual(10);
    expect(run.transitions[0].from_state).toBeNull();
    expect(run.transitions.at(-1)?.to_state).toBe(run.state);
  });

  it("reports, manifests and both languages", () => {
    for (const lang of ["en", "ne"] as const) {
      const report = ReportDocumentSchema.parse(mocks.mockReport("AN-1", lang));
      expect(report.language).toBe(lang);
      expect(report.limitations.length).toBeGreaterThan(0);
      expect(report.provenance.watermark.length).toBeGreaterThan(0);
      if (lang === "en") expect(report.provenance.watermark).toContain("SYNTHETIC");
    }
    expect(ReportManifestSchema.parse(mocks.mockReportManifest("AN-1")).artifacts).toHaveLength(2);
  });

  it("reference status, latest, sessions and models", () => {
    const status = ReferenceStatusSchema.parse(mocks.mockReferenceStatus());
    expect(status.device?.data_kind).toBe("synthetic");
    expect(status.warnings.join(" ")).toContain("SIMULATED");
    expect(ReferenceLatestSchema.parse(mocks.mockReferenceLatest()).frequency_hz).toBeNull();
    for (const session of mocks.mockSessions()) ReferenceSessionInfoSchema.parse(session);
    for (const model of mocks.mockModels()) {
      expect(ModelInfoSchema.parse(model).advisory).toBe(true);
      expect(model.notes.join(" ")).toContain("synthetic");
    }
    for (const port of [{ device: "COM3", description: "placeholder" }]) SerialPortSchema.parse(port);
  });
});

describe("uploadEvidence", () => {
  it("rejects without consent before any request is made", async () => {
    vi.resetModules();
    vi.stubEnv("NEXT_PUBLIC_USE_MOCKS", "1");
    const api = await import("@/lib/api");
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    const file = new File(["x"], "a.wav", { type: "audio/wav" });
    await expect(api.uploadEvidence(file, { consent_recorded: false }))
      .rejects.toMatchObject({ code: "CONSENT_REQUIRED" });
    expect(fetchSpy).not.toHaveBeenCalled();
  });

  it("resolves a manifest from the mocks when consent is recorded", async () => {
    vi.resetModules();
    vi.stubEnv("NEXT_PUBLIC_USE_MOCKS", "1");
    const api = await import("@/lib/api");
    const file = new File(["x"], "a.wav", { type: "audio/wav" });
    const progress: number[] = [];
    const manifest = await api.uploadEvidence(file, { consent_recorded: true }, (f) => progress.push(f));
    expect(manifest.evidence_id).toMatch(/^EV-/);
    expect(progress.at(-1)).toBe(1);
  });
});

describe("toIsoUtc", () => {
  it("converts a datetime-local value to ISO with Z", () => {
    expect(toIsoUtc("2026-11-10T10:07")).toBe("2026-11-10T10:07:00.000Z");
  });

  it("returns an empty string for empty or invalid input", () => {
    expect(toIsoUtc("")).toBe("");
    expect(toIsoUtc("not-a-date")).toBe("");
  });
});

describe("startExamination in integrated mode", () => {
  it("refuses to run without an ingested evidence id", async () => {
    vi.resetModules();
    vi.stubEnv("NEXT_PUBLIC_USE_MOCKS", "0");
    vi.stubEnv("NEXT_PUBLIC_BACKEND_MODE", "integrated");
    const api = await import("@/lib/api");
    const req: ExamineRequest = { audio_path: "", reference_source: "ref/session", evidence_id: null };
    await expect(api.startExamination(req)).rejects.toMatchObject({ code: "EVIDENCE_REQUIRED" });
  });
});
