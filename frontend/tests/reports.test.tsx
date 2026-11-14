import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as g from "@/lib/mocks/generators";
import type { FinalResult } from "@/lib/schemas";
import { ReportView } from "@/components/reports/ReportView";
import { EvidenceManifest } from "@/components/reports/EvidenceManifest";
import { reportTemplates } from "@/lib/i18n_science";
import { StatusSchema } from "@/lib/schemas";

vi.mock("@/components/PlotlyChart", () => ({
  PlotlyChart: ({ testId }: { testId?: string }) => <div data-testid={testId ?? "plotly-chart"} />,
}));

const FORBIDDEN = /fake|authentic/i;

function artifacts(final: FinalResult) {
  return {
    final,
    quality: g.qualityResult(),
    extraction: g.extractionResult(),
    match: g.matchResult(),
    edits: g.editResult(),
    reference: g.referenceResult(),
  };
}

beforeEach(() => {
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: false, status: 404, json: async () => ({}) })));
});

describe("ReportView", () => {
  it("shows the synthetic watermark for placeholder provenance", () => {
    render(<ReportView {...artifacts(g.finalResult("CONSISTENT_WITH_CLAIMED_INTERVAL"))} />);
    expect(screen.getByTestId("report-watermark")).toBeInTheDocument();
    expect(screen.getAllByText("SYNTHETIC DATA").length).toBeGreaterThan(0);
    expect(document.body.textContent ?? "").not.toMatch(FORBIDDEN);
  });

  it("shows the watermark when only one side is synthetic", () => {
    const final: FinalResult = {
      ...g.finalResult("INCONCLUSIVE"),
      data_provenance: { audio: "synthetic", reference: "measured" },
    };
    render(<ReportView {...artifacts(final)} />);
    expect(screen.getByTestId("report-watermark")).toBeInTheDocument();
  });

  it("omits the watermark when both sides are measured", () => {
    const final: FinalResult = {
      ...g.finalResult("CONSISTENT_WITH_CLAIMED_INTERVAL"),
      data_provenance: { audio: "measured", reference: "live" },
    };
    render(<ReportView {...artifacts(final)} />);
    expect(screen.queryByTestId("report-watermark")).not.toBeInTheDocument();
    expect(screen.queryByText("SYNTHETIC DATA")).not.toBeInTheDocument();
  });

  it("switches the headline and summary to Nepali and back", () => {
    render(<ReportView {...artifacts(g.finalResult("EDIT_INDICATORS"))} />);
    expect(screen.getByTestId("report-title")).toHaveTextContent("SAMAY ENF Analysis Report");
    expect(screen.getByTestId("report-summary")).toHaveTextContent(reportTemplates.EDIT_INDICATORS.en[0]);

    fireEvent.click(screen.getByTestId("report-lang-ne"));
    expect(screen.getByTestId("report-title")).toHaveTextContent("SAMAY ENF विश्लेषण प्रतिवेदन");
    expect(screen.getByTestId("report-summary")).toHaveTextContent(reportTemplates.EDIT_INDICATORS.ne[0]);
    expect(document.body.textContent ?? "").not.toMatch(FORBIDDEN);

    fireEvent.click(screen.getByTestId("report-lang-en"));
    expect(screen.getByTestId("report-title")).toHaveTextContent("SAMAY ENF Analysis Report");
  });

  it("renders five deterministic sentences for every status, each disclaiming proof", () => {
    for (const status of StatusSchema.options) {
      const { unmount } = render(<ReportView {...artifacts(g.finalResult(status))} />);
      const items = within(screen.getByTestId("report-summary")).getAllByRole("listitem");
      expect(items).toHaveLength(5);
      expect(items[4].textContent ?? "").toMatch(/not proof/);
      unmount();
    }
  });

  it("never prints an interval without its uncertainty line", () => {
    const final: FinalResult = {
      ...g.finalResult("CONSISTENT_WITH_CLAIMED_INTERVAL"),
      candidate_interval_utc: ["2026-01-01T00:00:12.000Z", "2026-01-01T00:10:12.000Z"],
    };
    render(<ReportView {...artifacts(final)} />);
    const blocks = screen.getAllByTestId("report-interval");
    expect(blocks).toHaveLength(2);
    for (const block of blocks) {
      expect(within(block).getByTestId("report-uncertainty-line")).toHaveTextContent("ms");
    }
  });

  it("falls back to inline SVG figures when Plotly snapshots are unavailable", () => {
    render(<ReportView {...artifacts(g.finalResult("INCONCLUSIVE"))} />);
    expect(screen.getByTestId("figure-overlay-svg")).toBeInTheDocument();
    expect(screen.getByTestId("figure-correlation-svg")).toBeInTheDocument();
    expect(screen.getByTestId("figure-cusum-svg")).toBeInTheDocument();
  });

  it("offers the agent tab only when the backend supplies bilingual text", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => ({ en: "Agent narrative EN.", ne: "एजेन्ट विवरण।" }),
    })));
    render(<ReportView {...artifacts(g.finalResult("INCONCLUSIVE"))} />);
    await waitFor(() => expect(screen.getByTestId("agent-tab")).toBeInTheDocument());
    fireEvent.click(screen.getByTestId("agent-tab"));
    expect(screen.getByText("Agent narrative EN.")).toBeInTheDocument();
  });
});

describe("EvidenceManifest", () => {
  it("lists the evidence hash and copies all hashes", async () => {
    const writeText = vi.fn(async () => undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<EvidenceManifest {...artifacts(g.finalResult("CONSISTENT_WITH_CLAIMED_INTERVAL"))} />);
    expect(screen.getByTestId("evidence-manifest")).toBeInTheDocument();
    expect(screen.getAllByText("0".repeat(64)).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByTestId("copy-hashes"));
    await waitFor(() => expect(writeText).toHaveBeenCalled());
    const copied = writeText.mock.calls as unknown as string[][];
    expect(copied[0][0]).toContain("final:");
    await waitFor(() => expect(screen.getByTestId("copied-badge")).toBeInTheDocument());
  });

  it("downloads the bundled result JSON and triggers print", () => {
    const createObjectURL = vi.fn(() => "blob:samay");
    const revokeObjectURL = vi.fn();
    Object.defineProperty(URL, "createObjectURL", { value: createObjectURL, configurable: true });
    Object.defineProperty(URL, "revokeObjectURL", { value: revokeObjectURL, configurable: true });
    const print = vi.fn();
    Object.defineProperty(window, "print", { value: print, configurable: true });

    render(<EvidenceManifest {...artifacts(g.finalResult("TECHNICAL_FAILURE"))} />);
    fireEvent.click(screen.getByTestId("download-json"));
    expect(createObjectURL).toHaveBeenCalled();
    expect(revokeObjectURL).toHaveBeenCalledWith("blob:samay");
    fireEvent.click(screen.getByTestId("print-report"));
    expect(print).toHaveBeenCalled();
  });
});
