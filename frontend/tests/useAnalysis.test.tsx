import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import * as g from "@/lib/mocks/generators";
import { readRecentIds, useAnalysis } from "@/lib/useAnalysis";

function res(status: number, body: unknown): Response {
  return {
    ok: status >= 200 && status < 300,
    status,
    text: async () => JSON.stringify(body),
  } as unknown as Response;
}

const NOT_READY = { error: { code: "RESULT_NOT_READY", message: "not available yet", details: null } };

function stubBackend(jobState: "running" | "completed" = "completed"): ReturnType<typeof vi.fn> {
  const fetchMock = vi.fn(async (url: string) =>
    url.includes("/api/science/jobs/")
      ? res(200, g.jobStatus("AN-00000001", jobState))
      : res(404, NOT_READY),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

describe("useAnalysis", () => {
  it("treats RESULT_NOT_READY as null artifacts, not an error", async () => {
    window.localStorage.setItem("samay.analyses", JSON.stringify(["AN-00000001"]));
    stubBackend("completed");

    const { result } = renderHook(() => useAnalysis());
    await waitFor(() => expect(result.current.analysisId).toBe("AN-00000001"));
    await waitFor(() => expect(result.current.job).not.toBeNull());
    await waitFor(() => expect(result.current.loading).toBe(false));

    expect(result.current.final).toBeNull();
    expect(result.current.quality).toBeNull();
    expect(result.current.extraction).toBeNull();
    expect(result.current.match).toBeNull();
    expect(result.current.edits).toBeNull();
    expect(result.current.error).toBeNull();
    expect(result.current.job?.state).toBe("completed");
  });

  it("lets the ?a= URL parameter win over localStorage", async () => {
    window.localStorage.setItem("samay.analyses", JSON.stringify(["AN-00000001"]));
    window.history.replaceState(null, "", "/?a=AN-000000ff");
    stubBackend("completed");

    const { result } = renderHook(() => useAnalysis());
    await waitFor(() => expect(result.current.analysisId).toBe("AN-000000ff"));
    expect(readRecentIds()[0]).toBe("AN-000000ff");
  });

  it("remembers at most the last ten analysis ids, newest first", async () => {
    stubBackend("completed");
    const { result } = renderHook(() => useAnalysis());
    await waitFor(() => expect(result.current.loading).toBe(false));

    act(() => {
      for (let i = 0; i < 12; i++) {
        result.current.setAnalysisId(`AN-${String(i).padStart(8, "0")}`);
      }
    });

    const ids = readRecentIds();
    expect(ids).toHaveLength(10);
    expect(ids[0]).toBe("AN-00000011");
    expect(new Set(ids).size).toBe(10);
  });

  it("keeps polling while the job is running and stops when completed", async () => {
    window.localStorage.setItem("samay.analyses", JSON.stringify(["AN-00000001"]));
    let jobCalls = 0;
    const fetchMock = vi.fn(async (url: string) => {
      if (url.includes("/api/science/jobs/")) {
        jobCalls += 1;
        return res(200, g.jobStatus("AN-00000001", jobCalls < 2 ? "running" : "completed"));
      }
      return res(404, NOT_READY);
    });
    vi.stubGlobal("fetch", fetchMock);

    const { result } = renderHook(() => useAnalysis());
    await waitFor(() => expect(result.current.job?.state).toBe("running"));
    await waitFor(() => expect(result.current.job?.state).toBe("completed"), { timeout: 4000 });
    const settled = jobCalls;
    await new Promise((r) => setTimeout(r, 300));
    expect(jobCalls).toBe(settled);
  });
});
