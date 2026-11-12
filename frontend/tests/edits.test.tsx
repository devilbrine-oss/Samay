import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import * as g from "@/lib/mocks/generators";
import type { EditResult } from "@/lib/schemas";
import {
  EventTable, NO_EVENTS_NOTE, PROVISIONAL_NOTE, STANDING_NOTE, TIME_SCALE_NOTE,
} from "@/components/edits/EventTable";
import { EditTimeline } from "@/components/edits/EditTimeline";
import { CusumPlot, GAP_LABEL } from "@/components/edits/CusumPlot";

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

describe("EventTable", () => {
  it("shows the provisional-thresholds chip when the detector is not validated", () => {
    render(<EventTable edits={g.editResult()} kind="placeholder" />);
    expect(screen.getByTestId("provisional-chip")).toHaveTextContent(PROVISIONAL_NOTE);
    expect(screen.getByText(STANDING_NOTE)).toBeInTheDocument();
    expect(screen.getByText(TIME_SCALE_NOTE)).toBeInTheDocument();
    expect(document.body.textContent ?? "").not.toMatch(FORBIDDEN);
  });

  it("hides the chip once the detector is validated", () => {
    const validated: EditResult = { ...g.editResult(), detector_validated: true };
    render(<EventTable edits={validated} kind="placeholder" />);
    expect(screen.queryByTestId("provisional-chip")).not.toBeInTheDocument();
    expect(screen.getByText(STANDING_NOTE)).toBeInTheDocument();
  });

  it("states that no events is not proof of an unedited recording", () => {
    render(<EventTable edits={{ ...g.editResult(), events: [] }} kind="placeholder" />);
    expect(screen.getByText(NO_EVENTS_NOTE)).toBeInTheDocument();
  });

  it("keeps review status local and expands features", () => {
    render(<EventTable edits={g.editResult()} kind="placeholder" />);
    const select = screen.getByTestId("review-select");
    expect(select).toHaveValue("candidate");
    fireEvent.change(select, { target: { value: "confirmed" } });
    expect(select).toHaveValue("confirmed");
    expect(screen.getByText("(local, not saved)")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Show \(1\)/ }));
    expect(screen.getByText("jump_z")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Hide" }));
    expect(screen.queryByText("jump_z")).not.toBeInTheDocument();
  });
});

describe("EditTimeline", () => {
  it("renders event regions and selects on click", () => {
    const onSelect = vi.fn();
    render(
      <EditTimeline edits={g.editResult()} durationS={600} selectedId={null} onSelect={onSelect} kind="placeholder" />,
    );
    const markers = screen.getAllByTestId("timeline-event");
    expect(markers).toHaveLength(1);
    fireEvent.click(markers[0]);
    expect(onSelect).toHaveBeenCalledWith("E1");
  });

  it("shows the no-events state on the timeline", () => {
    render(
      <EditTimeline edits={{ ...g.editResult(), events: [] }} durationS={600} selectedId={null} onSelect={vi.fn()} kind="placeholder" />,
    );
    expect(screen.getByText(NO_EVENTS_NOTE)).toBeInTheDocument();
  });
});

describe("CusumPlot", () => {
  it("stacks residual and CUSUM, marks gaps, and highlights the selection", () => {
    const edits = g.editResult();
    render(<CusumPlot edits={edits} selectedEvent={edits.events[0]} kind="placeholder" />);
    expect(screen.getByTestId("cusum-plot")).toHaveAttribute("data-traces", "3");
    expect(screen.getByText(GAP_LABEL)).toBeInTheDocument();
    expect(screen.getByText("threshold h = ±5")).toBeInTheDocument();
    const layout = JSON.parse(
      screen.getByTestId("cusum-plot").getAttribute("data-layout") ?? "{}",
    ) as { yaxis2?: unknown; shapes?: unknown[] };
    expect(layout.yaxis2).toBeDefined();
    expect((layout.shapes ?? []).length).toBeGreaterThan(2);
  });

  it("labels invalid runs as data gaps rather than edits", () => {
    const base = g.editResult();
    const series = base.series;
    if (!series) throw new Error("mock series missing");
    const residual = [...series.residual_z];
    for (let i = 100; i < 130; i++) residual[i] = null;
    const edits: EditResult = { ...base, series: { ...series, residual_z: residual } };
    render(<CusumPlot edits={edits} selectedEvent={null} kind="placeholder" />);
    const layout = JSON.parse(
      screen.getByTestId("cusum-plot").getAttribute("data-layout") ?? "{}",
    ) as { annotations?: Array<{ text?: string }> };
    expect((layout.annotations ?? []).some((a) => a.text === "data gap")).toBe(true);
    expect(within(screen.getByTestId("cusum-plot")).queryByText(/edit detected/i)).not.toBeInTheDocument();
  });
});
