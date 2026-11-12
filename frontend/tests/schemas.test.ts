import { describe, expect, it, vi } from "vitest";
import {
  DataKindSchema, DemoScenarioSchema, EditResultSchema, ErrorResponseSchema,
  ExamineRequestSchema, ExtractionResultSchema, FinalResultSchema, JobStatusSchema,
  MatchResultSchema, QualityClassSchema, QualityResultSchema, ReferenceResultSchema,
  SpectrogramViewSchema, StatusSchema, TraceKindSchema, TraceModelSchema,
  UploadAudioResponseSchema,
} from "@/lib/schemas";
import * as g from "@/lib/mocks/generators";
import { mockScenarios, mockUpload } from "@/lib/mocks";

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

describe("mocks are schema-valid", () => {
  it("parses the reference trace and breaks the line at the gap", () => {
    const t = g.referenceTrace();
    expect(TraceModelSchema.safeParse(t).success).toBe(true);
    expect(t.kind).toBe("reference");
    expect(t.data_kind).toBe("placeholder");
    expect(t.freq_hz).toHaveLength(600);
    expect(t.freq_hz[250]).toBeNull();
    expect(t.valid[250]).toBe(false);
    expect(t.valid[0]).toBe(true);
  });

  it("parses estimator B and the fused audio trace", () => {
    expect(TraceModelSchema.safeParse(g.referenceEstimatorB()).success).toBe(true);
    const fused = g.audioFusedTrace();
    expect(TraceModelSchema.safeParse(fused).success).toBe(true);
    expect(fused.kind).toBe("audio_fused");
  });

  it("parses the reference result with health + gaps", () => {
    const r = g.referenceResult();
    expect(ReferenceResultSchema.safeParse(r).success).toBe(true);
    expect(r.data_kind).toBe("placeholder");
    expect(r.precision_claim).toBe("not_validated");
    expect(r.health.gaps).toHaveLength(1);
    expect(r.health.gaps[0].reason).toBeTruthy();
  });

  it("parses quality with three harmonics", () => {
    const q = g.qualityResult();
    expect(QualityResultSchema.safeParse(q).success).toBe(true);
    expect(q.quality_class).toBe("usable");
    expect(q.harmonic_quality).toHaveLength(3);
    expect(q.harmonic_quality.map((h) => h.harmonic)).toEqual([2, 3, 4]);
  });

  it("parses extraction with harmonic traces keyed by k", () => {
    const x = g.extractionResult();
    expect(ExtractionResultSchema.safeParse(x).success).toBe(true);
    expect(Object.keys(x.harmonic_traces)).toEqual(["2", "3", "4"]);
    expect(x.harmonic_traces["2"].kind).toBe("audio_harmonic");
    expect(x.fused).not.toBeNull();
    expect(x.audio.data_kind).toBe("placeholder");
  });

  it("parses a match whose curve peaks at the true lag", () => {
    const m = g.matchResult();
    expect(MatchResultSchema.safeParse(m).success).toBe(true);
    expect(m.searched).toBe(true);
    expect(m.candidates[0].lag_s).toBe(g.TRUE_LAG_S);
    expect(m.null_scores).toHaveLength(500);
    const curve = m.correlation_curve;
    expect(curve).not.toBeNull();
    if (curve) {
      const idx = curve.lags_s.indexOf(g.TRUE_LAG_S);
      expect(idx).toBeGreaterThan(-1);
      expect(curve.rho[idx]).toBeGreaterThan(0.5);
    }
  });

  it("parses edits with one event and a CUSUM series", () => {
    const e = g.editResult();
    expect(EditResultSchema.safeParse(e).success).toBe(true);
    expect(e.events).toHaveLength(1);
    expect(e.detector_validated).toBe(false);
    expect(e.series?.cusum_pos).toHaveLength(600);
  });

  it("parses all five FinalResult variants", () => {
    for (const status of StatusSchema.options) {
      const f = g.finalResult(status);
      expect(FinalResultSchema.safeParse(f).success).toBe(true);
      expect(f.status).toBe(status);
      expect(f.data_provenance.audio).toBe("placeholder");
      expect(f.limitations.join(" ")).toMatch(/not a SAMAY measurement/);
    }
  });

  it("parses every job state, the spectrogram, scenarios and upload", () => {
    for (const state of ["pending", "running", "completed", "inconclusive", "failed"] as const) {
      expect(JobStatusSchema.safeParse(g.jobStatus("AN-1", state)).success).toBe(true);
    }
    for (const k of [2, 3, 4]) {
      expect(SpectrogramViewSchema.safeParse(g.spectrogramView(k)).success).toBe(true);
    }
    expect(DemoScenarioSchema.array().safeParse(mockScenarios()).success).toBe(true);
    expect(UploadAudioResponseSchema.safeParse(mockUpload("a.wav", 1234)).success).toBe(true);
  });

  it("parses the nested ErrorResponse and an ExamineRequest", () => {
    expect(ErrorResponseSchema.safeParse({
      error: { code: "RESULT_NOT_READY", message: "not yet", details: null },
    }).success).toBe(true);
    expect(ExamineRequestSchema.safeParse({
      audio_path: "datasets/uploads/a.wav",
      reference_source: "datasets/synthetic/A/reference.csv",
      claimed_interval_utc: ["2026-01-01T00:00:00.000Z", "2026-01-01T00:10:00.000Z"],
    }).success).toBe(true);
  });
});

describe("schemas reject mutated copies", () => {
  it("rejects a wrong Status enum", () => {
    const bad = clone(g.finalResult("INCONCLUSIVE")) as Record<string, unknown>;
    bad.status = "CONSISTENT"; // short form is NOT a contract literal
    expect(FinalResultSchema.safeParse(bad).success).toBe(false);
  });

  it("rejects a wrong QualityClass enum", () => {
    const bad = clone(g.qualityResult()) as Record<string, unknown>;
    bad.quality_class = "marginal";
    expect(QualityResultSchema.safeParse(bad).success).toBe(false);
    expect(QualityClassSchema.safeParse("weak").success).toBe(true);
  });

  it("rejects a wrong DataKind and TraceKind", () => {
    expect(DataKindSchema.safeParse("fake").success).toBe(false);
    expect(TraceKindSchema.safeParse("audio").success).toBe(false);
    const bad = clone(g.referenceTrace()) as Record<string, unknown>;
    bad.data_kind = "simulated";
    expect(TraceModelSchema.safeParse(bad).success).toBe(false);
  });

  it("rejects wrong types", () => {
    const bad = clone(g.referenceTrace()) as Record<string, unknown>;
    bad.step_s = "1";
    expect(TraceModelSchema.safeParse(bad).success).toBe(false);

    const badMatch = clone(g.matchResult()) as Record<string, unknown>;
    badMatch.null_scores = "0.1,0.2";
    expect(MatchResultSchema.safeParse(badMatch).success).toBe(false);

    const badEdit = clone(g.editResult()) as Record<string, unknown>;
    badEdit.events = [{ event_id: 7 }];
    expect(EditResultSchema.safeParse(badEdit).success).toBe(false);
  });

  it("rejects a malformed ISO datetime", () => {
    const bad = clone(g.finalResult("INCONCLUSIVE")) as Record<string, unknown>;
    bad.created_utc = "yesterday";
    expect(FinalResultSchema.safeParse(bad).success).toBe(false);
  });

  it("passes unknown backend keys through on result models", () => {
    const extended = { ...g.finalResult("INCONCLUSIVE"), future_field: { a: 1 } };
    const parsed = FinalResultSchema.safeParse(extended);
    expect(parsed.success).toBe(true);
    if (parsed.success) expect(parsed.data.future_field).toEqual({ a: 1 });
  });
});

describe("generators are deterministic and never use Math.random", () => {
  it("produces identical output for identical seeds", () => {
    expect(g.referenceTrace(7)).toEqual(g.referenceTrace(7));
    expect(g.matchResult(41)).toEqual(g.matchResult(41));
    expect(g.referenceTrace(7).freq_hz).not.toEqual(g.referenceTrace(8).freq_hz);
  });

  it("does not call Math.random", () => {
    const spy = vi.spyOn(Math, "random");
    g.referenceResult();
    g.extractionResult();
    g.matchResult();
    g.editResult();
    g.spectrogramView(3);
    expect(spy).not.toHaveBeenCalled();
  });

  it("emits a decodable WAV data URI for offline audio", () => {
    const uri = g.mockAudioDataUri();
    expect(uri.startsWith("data:audio/wav;base64,")).toBe(true);
    expect(uri.length).toBeGreaterThan(1000);
    expect(g.mockAudioDataUri()).toBe(uri);
  });
});
