import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import * as g from "@/lib/mocks/generators";
import type { FinalResult, MatchResult } from "@/lib/schemas";
import { VerdictCard } from "@/components/matching/VerdictCard";
import { NullHistogram, NULL_CAPTION } from "@/components/matching/NullHistogram";
import { CorrelationPlot } from "@/components/matching/CorrelationPlot";
import { CandidateTable } from "@/components/matching/CandidateTable";
import { UncertaintyBreakdown } from "@/components/matching/UncertaintyBreakdown";
import { OverlayPlot } from "@/components/matching/OverlayPlot";

vi.mock("@/components/PlotlyChart", () => ({
  PlotlyChart: ({
    testId, data, layout,
  }: {
    testId?: string;
    data: readonly Record<string, unknown>[];
    layout?: Record<string, unknown>;
  }) => (
    <div
      data-testid={testId ?? "plotly-chart"}
      data-traces={String(data.length)}
      data-layout={JSON.stringify(layout ?? {})}
    />
  ),
}));

const FORBIDDEN = /fake|authentic/i;

function withIntervals(): { final: FinalResult; match: MatchResult } {
  const match: MatchResult = {
    ...g.matchResult(),
    candidate_interval_utc: ["2026-01-01T00:00:12.000Z", "2026-01-01T00:10:12.000Z"],
    claimed_interval_utc: ["2026-01-01T00:02:00.000Z", "2026-01-01T00:12:00.000Z"],
  };
  const final: FinalResult = {
    ...g.finalResult("CONSISTENT_WITH_CLAIMED_INTERVAL"),
    candidate_interval_utc: match.candidate_interval_utc,
    claimed_interval_utc: match.claimed_interval_utc,
  };
  return { final, match };
}

describe("VerdictCard", () => {
  it("never renders an interval without an uncertainty line", () => {
    const { final, match } = withIntervals();
    render(<VerdictCard final={final} match={match} kind="placeholder" />);
    const blocks = screen.getAllByTestId(/-interval$/);
    expect(blocks).toHaveLength(2);
    for (const block of blocks) {
      expect(within(block).getByTestId("uncertainty-line")).toHaveTextContent("uncalibrated");
    }
    expect(document.body.textContent ?? "").not.toMatch(FORBIDDEN);
  });

  it("still shows the uncertainty line when no interval was estimated", () => {
    render(<VerdictCard final={g.finalResult("INCONCLUSIVE")} match={g.matchResult()} kind="placeholder" />);
    const blocks = screen.getAllByTestId(/-interval$/);
    for (const block of blocks) {
      expect(within(block).getByTestId("uncertainty-line")).toBeInTheDocument();
      expect(block.textContent).toContain("—");
    }
  });

  it("translates reason codes and keeps the raw code as a tooltip", () => {
    render(<VerdictCard final={g.finalResult("EDIT_INDICATORS")} match={g.matchResult()} kind="placeholder" />);
    const chips = screen.getAllByTestId("reason-chip");
    expect(chips.length).toBeGreaterThan(0);
    expect(chips.some((c) => c.getAttribute("title") === "SYNTHETIC_DATA")).toBe(true);
    expect(chips.some((c) => c.textContent === "Synthetic / illustrative data")).toBe(true);
  });

  it("labels a differing timestamp assessment", () => {
    const final: FinalResult = {
      ...g.finalResult("EDIT_INDICATORS"),
      timestamp_assessment: "CONSISTENT_WITH_CLAIMED_INTERVAL",
    };
    render(<VerdictCard final={final} match={g.matchResult()} kind="placeholder" />);
    expect(screen.getByTestId("timestamp-assessment")).toHaveTextContent("Timestamp assessment");
  });
});

describe("NullHistogram", () => {
  it("marks the observed maximum and states the search-maxima comparison", () => {
    const match = g.matchResult();
    render(<NullHistogram match={match} kind="placeholder" />);
    expect(screen.getByTestId("observed-marker")).toHaveTextContent("Observed max ρ = 0.8600");
    expect(screen.getByTestId("null-histogram")).toBeInTheDocument();
    expect(screen.getByText(NULL_CAPTION)).toBeInTheDocument();
    expect(screen.getByTestId("null-p-formula")).toHaveTextContent(`(${match.null_replicates} + 1)`);
  });

  it("shows the unavailable reason when the empirical p-value is null", () => {
    const match: MatchResult = {
      ...g.matchResult(),
      empirical_p_value: null,
      p_value_unavailable_reason: "too few replicates",
    };
    render(<NullHistogram match={match} kind="placeholder" />);
    expect(screen.getByText(/too few replicates/)).toBeInTheDocument();
    expect(screen.queryByTestId("null-p-formula")).not.toBeInTheDocument();
  });
});

describe("CorrelationPlot", () => {
  it("draws the claimed-lag marker only when a claim exists", () => {
    const noClaim = g.matchResult();
    const { rerender } = render(<CorrelationPlot match={noClaim} kind="placeholder" />);
    expect(screen.queryByTestId("claimed-lag-legend")).not.toBeInTheDocument();

    const { match } = withIntervals();
    rerender(<CorrelationPlot match={match} kind="placeholder" />);
    expect(screen.getByTestId("claimed-lag-legend")).toHaveTextContent("Claimed lag 120.0 s");

    const layout = JSON.parse(
      screen.getByTestId("correlation-plot").getAttribute("data-layout") ?? "{}",
    ) as { shapes?: Array<{ line?: { dash?: string } }> };
    expect((layout.shapes ?? []).some((s) => s.line?.dash === "dash")).toBe(true);
  });

  it("shades the contiguous peak band", () => {
    render(<CorrelationPlot match={g.matchResult()} kind="placeholder" />);
    expect(screen.getByText(/Peak width \(ρ within 0\.05\)/)).toBeInTheDocument();
  });
});

describe("CandidateTable", () => {
  it("selects an alternative lag on click and on keyboard", () => {
    const onSelect = vi.fn();
    render(<CandidateTable match={g.matchResult()} kind="placeholder" selectedLagS={12} onSelect={onSelect} />);
    const rows = screen.getAllByTestId("candidate-row");
    expect(rows[0]).toHaveAttribute("data-selected", "true");
    fireEvent.click(rows[1]);
    expect(onSelect).toHaveBeenCalledWith(-180);
    fireEvent.keyDown(rows[1], { key: "Enter" });
    expect(onSelect).toHaveBeenCalledTimes(2);
  });
});

describe("UncertaintyBreakdown", () => {
  it("reports the RSS total and the uncalibrated label", () => {
    render(
      <UncertaintyBreakdown
        components={{ reference_clock: 3, audio_clock: 4 }}
        totalMs={null}
        status="uncalibrated"
        kind="placeholder"
      />,
    );
    expect(screen.getByTestId("uncertainty-total")).toHaveTextContent("± 5.0 ms");
    expect(screen.getByText("uncertainty budget estimate — uncalibrated")).toBeInTheDocument();
  });
});

describe("OverlayPlot", () => {
  it("loads the reference window and overlays the fused audio trace", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({
      ok: true,
      status: 200,
      text: async () => JSON.stringify(g.referenceResult()),
    })));
    render(<OverlayPlot match={g.matchResult()} extraction={g.extractionResult()} selectedLagS={12} />);
    await waitFor(() => expect(screen.getByTestId("overlay-plot")).toHaveAttribute("data-traces", "2"));
    expect(screen.getByText(/Reference window ± 5 min/)).toBeInTheDocument();
  });
});
