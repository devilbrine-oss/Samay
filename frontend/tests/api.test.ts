import { beforeEach, describe, expect, it, vi } from "vitest";
import * as g from "@/lib/mocks/generators";
import type { JobStatus } from "@/lib/schemas";

function res(status: number, body: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => JSON.stringify(body),
  } as unknown as Response;
}

const NOT_READY = { error: { code: "RESULT_NOT_READY", message: "not available yet", details: null } };

async function loadApi(mocksOn: "0" | "1", mode: "standalone" | "integrated" = "standalone") {
  vi.resetModules();
  vi.stubEnv("NEXT_PUBLIC_USE_MOCKS", mocksOn);
  vi.stubEnv("NEXT_PUBLIC_BACKEND_MODE", mode);
  return import("@/lib/api");
}

beforeEach(() => {
  vi.resetModules();
});

describe("partial results", () => {
  it("tryGet returns null on 404 RESULT_NOT_READY", async () => {
    const fetchMock = vi.fn(async (url: string) => {
      expect(url).toContain("/api/analysis/AN-00000001/final");
      return res(404, NOT_READY);
    });
    vi.stubGlobal("fetch", fetchMock);
    const api = await loadApi("0");
    await expect(api.tryGet(() => api.getFinal("AN-00000001"))).resolves.toBeNull();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("tryGet rethrows errors that are not RESULT_NOT_READY", async () => {
    vi.stubGlobal("fetch", vi.fn(async () =>
      res(500, { error: { code: "INTERNAL_ERROR", message: "boom", details: null } })));
    const api = await loadApi("0");
    await expect(api.tryGet(() => api.getFinal("AN-1"))).rejects.toBeInstanceOf(api.ApiError);
  });
});

describe("request", () => {
  it("unwraps the nested ErrorResponse envelope", async () => {
    vi.stubGlobal("fetch", vi.fn(async () =>
      res(400, { error: { code: "PATH_NOT_ALLOWED", message: "outside data root", details: { path: "../x" } } })));
    const api = await loadApi("0");
    await expect(api.getFinal("AN-1")).rejects.toMatchObject({
      status: 400, code: "PATH_NOT_ALLOWED", message: "outside data root",
    });
  });

  it("throws SCHEMA_MISMATCH and logs the zod issues", async () => {
    const spy = vi.spyOn(console, "error").mockImplementation(() => undefined);
    vi.stubGlobal("fetch", vi.fn(async () => res(200, { not_a_final_result: true })));
    const api = await loadApi("0");
    await expect(api.getFinal("AN-1")).rejects.toMatchObject({ code: "SCHEMA_MISMATCH" });
    expect(spy).toHaveBeenCalled();
  });

  it("parses a valid payload and forwards the AbortSignal", async () => {
    const body = g.finalResult("EDIT_INDICATORS", "AN-00000001");
    let seenInit: RequestInit | undefined;
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      seenInit = init;
      expect(url).toBe("http://localhost:8000/api/analysis/AN-00000001/final");
      return res(200, body);
    }));
    const api = await loadApi("0");
    const ctrl = new AbortController();
    const final = await api.getFinal("AN-00000001", ctrl.signal);
    expect(final.status).toBe("EDIT_INDICATORS");
    expect(seenInit?.signal).toBe(ctrl.signal);
  });

  it("uses /trace for extraction and /science/jobs for jobs", async () => {
    const urls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string) => {
      urls.push(url);
      return res(200, url.includes("/jobs/") ? g.jobStatus("AN-1") : g.extractionResult());
    }));
    const api = await loadApi("0");
    await api.getTrace("AN-1");
    await api.getJob("AN-1");
    expect(urls[0]).toContain("/api/analysis/AN-1/trace");
    expect(urls[1]).toContain("/api/science/jobs/AN-1");
  });
});

describe("startExamination backend mode", () => {
  it("posts to the standalone science route", async () => {
    const urls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string) => { urls.push(url); return res(202, g.jobStatus("AN-1", "pending")); }));
    const api = await loadApi("0", "standalone");
    await api.startExamination({ audio_path: "a.wav", reference_source: "r.csv" });
    expect(urls[0]).toContain("/api/science/examine");
  });

  it("posts the evidence id to the integrated route when configured", async () => {
    const urls: string[] = [];
    const bodies: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
      urls.push(url);
      bodies.push(String(init?.body ?? ""));
      return res(202, g.jobStatus("AN-1", "pending"));
    }));
    const api = await loadApi("0", "integrated");
    await api.startExamination({ audio_path: "a.wav", reference_source: "r.csv", evidence_id: "EV-20261110-100000" });
    expect(urls[0]).toContain("/api/analysis/start");
    expect(JSON.parse(bodies[0])).toMatchObject({
      evidence_id: "EV-20261110-100000", reference_source: "r.csv",
    });
  });

  it("refuses the integrated route without an evidence id", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const api = await loadApi("0", "integrated");
    await expect(api.startExamination({ audio_path: "a.wav", reference_source: "r.csv" }))
      .rejects.toMatchObject({ code: "EVIDENCE_REQUIRED" });
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe("pollJob", () => {
  it("stops polling once the job is completed", async () => {
    vi.useFakeTimers();
    let call = 0;
    const fetchMock = vi.fn(async () => {
      const job = call === 0 ? g.jobStatus("AN-1", "running") : g.jobStatus("AN-1", "completed");
      call += 1;
      return res(200, job);
    });
    vi.stubGlobal("fetch", fetchMock);
    const api = await loadApi("0");

    const updates: JobStatus[] = [];
    const promise = api.pollJob("AN-1", { onUpdate: (j) => updates.push(j), intervalMs: 800 });
    await vi.advanceTimersByTimeAsync(900);
    const job = await promise;

    expect(job.state).toBe("completed");
    expect(updates.map((u) => u.state)).toEqual(["running", "completed"]);
    expect(fetchMock).toHaveBeenCalledTimes(2);

    await vi.advanceTimersByTimeAsync(5000);
    expect(fetchMock).toHaveBeenCalledTimes(2); // no polling after terminal state
  });

  it("also stops on failed and inconclusive", async () => {
    for (const state of ["failed", "inconclusive"] as const) {
      vi.useFakeTimers();
      const fetchMock = vi.fn(async () => res(200, g.jobStatus("AN-1", state)));
      vi.stubGlobal("fetch", fetchMock);
      const api = await loadApi("0");
      const promise = api.pollJob("AN-1", { intervalMs: 800 });
      await vi.advanceTimersByTimeAsync(10);
      expect((await promise).state).toBe(state);
      expect(fetchMock).toHaveBeenCalledTimes(1);
      vi.useRealTimers();
    }
  });
});

describe("mock mode makes no network requests", () => {
  it("serves artifacts, audio and uploads entirely offline", async () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const api = await loadApi("1");
    expect(api.USE_MOCKS).toBe(true);

    const finalPromise = api.getFinal("AN-OFFLINE");
    const refPromise = api.getReferenceTrace("latest");
    const uploadPromise = api.uploadAudio(
      new File(["abc"], "evidence.wav", { type: "audio/wav" }),
      () => undefined,
    );
    await vi.advanceTimersByTimeAsync(600);

    const final = await finalPromise;
    const reference = await refPromise;
    const upload = await uploadPromise;

    expect(final.data_provenance.audio).toBe("placeholder");
    expect(reference.data_kind).toBe("placeholder");
    expect(upload.original_name).toBe("evidence.wav");
    expect(api.audioUrl("AN-OFFLINE").startsWith("data:audio/wav;base64,")).toBe(true);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("builds a real audio URL when mocks are off", async () => {
    const api = await loadApi("0");
    expect(api.audioUrl("AN-1")).toBe("http://localhost:8000/api/analysis/AN-1/audio");
  });
});
