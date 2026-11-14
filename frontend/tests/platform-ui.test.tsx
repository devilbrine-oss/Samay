import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("@/lib/api", () => {
  class MockApiError extends Error {
    status = 0;
    code = "";
    details = null;
  }
  return {
    ApiError: MockApiError,
    BACKEND_MODE: "integrated",
    USE_MOCKS: false,
    API_TOKEN: "",
    toIsoUtc: (value: string) => value,
    getReport: vi.fn(),
    getReportManifest: vi.fn(),
    reportDownloadUrl: vi.fn(() => "about:blank"),
    getReferenceStatus: vi.fn(),
    getReferenceLatest: vi.fn(),
    listSerialPorts: vi.fn(async () => []),
    startSimulator: vi.fn(),
    startSerial: vi.fn(),
    startTcp: vi.fn(),
    stopReference: vi.fn(),
    uploadEvidence: vi.fn(),
    uploadAudio: vi.fn(),
  };
});

import * as api from "@/lib/api";
import { mockReferenceLatest, mockReferenceStatus, mockReport, mockReportManifest } from "@/lib/mocks";
import { StateTimeline } from "@/components/examine/StateTimeline";
import { BackendReport } from "@/components/reports/BackendReport";
import { DeviceCard } from "@/components/live/DeviceCard";
import { UploadPanel } from "@/components/examine/UploadPanel";
import type { AnalysisRun } from "@/lib/schemas";

const T0 = "2026-11-10T10:07:00.000Z";

function runWith(states: AnalysisRun["transitions"][number]["to_state"][]): AnalysisRun {
  return {
    analysis_id: "AN-TEST", evidence_id: "EV-TEST", reference_source: "ref", claimed_interval_utc: null,
    state: states[states.length - 1], final_status: null, created_utc: T0, updated_utc: T0,
    algorithm_version: "ENF-1.0.0", config_hash: null, error: null, executor: "science_examiner",
    transitions: states.map((to_state, index) => ({
      analysis_id: "AN-TEST", from_state: index === 0 ? null : states[index - 1],
      to_state, at_utc: T0, tool: "test", duration_ms: null, ok: true, message: null,
    })),
  };
}

describe("StateTimeline", () => {
  it("greys out every stage a quality-gate failure never reached", () => {
    render(<StateTimeline run={runWith(["RECEIVED", "HASHED", "INSPECTED", "QUALITY_CHECK", "INSUFFICIENT_SIGNAL"])} />);
    expect(screen.getByText("insufficient signal")).toBeInTheDocument();
    expect(screen.getByText("extracted")).toBeInTheDocument();
    // RECEIVED..QUALITY_CHECK done, INSUFFICIENT_SIGNAL failed, the rest skipped.
    expect(screen.getAllByText("skipped").length).toBeGreaterThanOrEqual(6);
    expect(screen.getAllByLabelText("completed").length).toBe(4);
    expect(screen.getAllByText("!").length).toBeGreaterThanOrEqual(1);
  });

  it("marks every admitted stage completed before the current one", () => {
    render(<StateTimeline run={runWith(["RECEIVED", "HASHED", "INSPECTED", "QUALITY_CHECK"])} />);
    expect(screen.getAllByLabelText("completed").length).toBe(3);
    expect(screen.getAllByLabelText("current").length).toBe(1);
    expect(screen.getAllByLabelText("skipped").length).toBeGreaterThan(0);
  });
});

describe("BackendReport", () => {
  it("renders every limitation, the watermark and the artifact manifest", async () => {
    const report = mockReport("AN-TEST", "en");
    report.limitations = ["Uncertainty budget is uncalibrated.", "Edit detectors are unvalidated."];
    vi.mocked(api.getReport).mockResolvedValue(report);
    vi.mocked(api.getReportManifest).mockResolvedValue(mockReportManifest("AN-TEST"));

    render(<BackendReport analysisId="AN-TEST" />);

    await waitFor(() => expect(screen.getByText(report.headline)).toBeInTheDocument());
    for (const line of report.limitations) expect(screen.getByText(line)).toBeInTheDocument();
    expect(screen.getAllByText(report.provenance.watermark).length).toBeGreaterThan(0);
    expect(screen.getByText("report_en")).toBeInTheDocument();
    expect(screen.getByText("Download Markdown")).toHaveAttribute("href", "about:blank");
  });

  it("explains that the report is not ready yet", () => {
    render(<BackendReport analysisId={null} />);
    expect(screen.getByText("The backend report has not been generated yet")).toBeInTheDocument();
  });
});

describe("DeviceCard", () => {
  it("shows the simulated banner, the device fields and an em dash for a stale reading", async () => {
    vi.mocked(api.getReferenceStatus).mockResolvedValue(mockReferenceStatus());
    vi.mocked(api.getReferenceLatest).mockResolvedValue({
      ...mockReferenceLatest(), frequency_hz: null, note: "no active session",
    });

    render(<DeviceCard />);

    await waitFor(() => expect(screen.getByText("SAMAY-SIM")).toBeInTheDocument());
    expect(screen.getByText("SIMULATED DEVICE — not a measurement")).toBeInTheDocument();
    expect(screen.getByText("—")).toBeInTheDocument();
    expect(screen.getByText("no active session")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start" })).toBeEnabled();
  });

  it("starts the simulator with the documented defaults", async () => {
    vi.mocked(api.getReferenceStatus).mockResolvedValue(mockReferenceStatus());
    vi.mocked(api.getReferenceLatest).mockResolvedValue(mockReferenceLatest());
    vi.mocked(api.startSimulator).mockResolvedValue(mockReferenceStatus().device
      ? { session_id: "REF-1", device_id: "SAMAY-SIM", source_kind: "synthetic", data_kind: "synthetic",
          start_utc: null, end_utc: null, n_blocks: 0, n_samples: 0, n_gaps: 0, fs_nominal_hz: 2000,
          clock_sync_source: null, clock_uncertainty_ms: null, status: "active", path: "reference/REF-1",
          calibration_id: null, created_utc: null } : mockReferenceStatus().active_session!);

    render(<DeviceCard />);
    fireEvent.click(await screen.findByRole("button", { name: "Start" }));
    await waitFor(() => expect(api.startSimulator).toHaveBeenCalledWith({ duration_s: 120, speedup: 20 }));
  });
});

describe("UploadPanel consent gate", () => {
  it("keeps the file input disabled until consent is recorded", () => {
    const onConsentChange = vi.fn();
    const { rerender } = render(
      <UploadPanel onUploaded={vi.fn()} consent={false} onConsentChange={onConsentChange} />,
    );
    const input = (): HTMLInputElement => document.querySelector('input[type="file"]') as HTMLInputElement;
    expect(input()).toBeDisabled();
    fireEvent.click(screen.getByRole("checkbox"));
    expect(onConsentChange).toHaveBeenCalledWith(true);

    rerender(<UploadPanel onUploaded={vi.fn()} consent onConsentChange={onConsentChange} />);
    expect(input()).toBeEnabled();
  });
});
