import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import * as g from "@/lib/mocks/generators";
import { HarmonicTraces } from "@/components/extraction/HarmonicTraces";
import { WindowQualityStrip } from "@/components/extraction/WindowQualityStrip";
import { QualityTable } from "@/components/extraction/QualityTable";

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
      data-series={JSON.stringify(data.map((d) => ({ name: d.name, visible: d.visible })))}
    />
  ),
}));

const FORBIDDEN = /fake|authentic/i;

function layoutOf(testId: string): Record<string, unknown> {
  return JSON.parse(screen.getByTestId(testId).getAttribute("data-layout") ?? "{}") as Record<string, unknown>;
}
function seriesOf(testId: string): Array<{ name: unknown; visible: unknown }> {
  return JSON.parse(screen.getByTestId(testId).getAttribute("data-series") ?? "[]") as Array<{ name: unknown; visible: unknown }>;
}

describe("HarmonicTraces", () => {
  it("plots three harmonics plus the fused trace", () => {
    render(<HarmonicTraces extraction={g.extractionResult()} />);
    const series = seriesOf("harmonic-traces");
    expect(series.map((s) => s.name)).toEqual(["k=2", "k=3", "k=4", "fused"]);
    expect(document.body.textContent ?? "").not.toMatch(FORBIDDEN);
  });

  it("enables and disables individual harmonics", () => {
    render(<HarmonicTraces extraction={g.extractionResult()} />);
    const toggle = screen.getByRole("button", { name: "k=3" });
    expect(toggle).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-pressed", "false");
    const k3 = seriesOf("harmonic-traces").find((s) => s.name === "k=3");
    expect(k3?.visible).toBe("legendonly");
    fireEvent.click(toggle);
    expect(seriesOf("harmonic-traces").find((s) => s.name === "k=3")?.visible).toBe(true);
  });

  it("switches the y mode to deviation in mHz", () => {
    render(<HarmonicTraces extraction={g.extractionResult()} />);
    expect((layoutOf("harmonic-traces").yaxis as Record<string, unknown>).title).toContain("Hz");
    fireEvent.click(screen.getByLabelText("Deviation from 50 Hz (mHz)"));
    expect((layoutOf("harmonic-traces").yaxis as Record<string, unknown>).title).toBe("Deviation (mHz)");
  });

  it("shades weak and disagreeing windows only when enabled", () => {
    const extraction = {
      ...g.extractionResult(),
      disagreement_mask: g.audioFusedTrace().t_s.map((_, i) => i >= 100 && i < 120),
    };
    render(<HarmonicTraces extraction={extraction} />);
    const shaded = (layoutOf("harmonic-traces").shapes as unknown[] | undefined) ?? [];
    expect(shaded.length).toBeGreaterThan(0);
    fireEvent.click(screen.getByLabelText("Highlight weak/disagreeing windows"));
    expect(((layoutOf("harmonic-traces").shapes as unknown[] | undefined) ?? []).length).toBe(0);
  });
});

describe("WindowQualityStrip", () => {
  it("renders a single-row quality heat strip aligned to the trace", () => {
    render(<WindowQualityStrip trace={g.audioFusedTrace()} />);
    const layout = layoutOf("window-quality-strip");
    expect(layout.showlegend).toBe(false);
    expect(screen.getByTestId("window-quality-strip")).toHaveAttribute("data-traces", "1");
  });
});

describe("QualityTable", () => {
  it("lists every harmonic with usability marks", () => {
    const extraction = g.extractionResult();
    render(<QualityTable quality={extraction.quality} extraction={extraction} />);
    const table = screen.getByTestId("quality-table");
    expect(within(table).getByText("k=2")).toBeInTheDocument();
    expect(within(table).getAllByText("✓").length).toBe(3);
    expect(screen.getByText("usable")).toBeInTheDocument();
    expect(document.body.textContent ?? "").not.toMatch(FORBIDDEN);
  });

  it("hides the ML card when ml_quality is absent and shows it when present", () => {
    const extraction = g.extractionResult();
    const { rerender } = render(<QualityTable quality={extraction.quality} extraction={extraction} />);
    expect(screen.queryByText(/ML assistant/)).not.toBeInTheDocument();
    rerender(
      <QualityTable
        quality={{ ...extraction.quality, ml_quality: { confidence: 0.71, model: "advisory-v1" } }}
        extraction={extraction}
      />,
    );
    expect(screen.getByText(/ML assistant \(advisory; deterministic features above are authoritative\)/)).toBeInTheDocument();
    expect(screen.getByText("advisory-v1")).toBeInTheDocument();
  });
});
