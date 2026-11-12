"use client";
import type { PlotDatum, PlotLayout } from "react-plotly.js/factory";
import type { DataKind, EditEvent, EditResult } from "@/lib/schemas";
import { Card } from "@/components/Card";
import { DataKindBadge } from "@/components/DataKindBadge";
import { EmptyState } from "@/components/EmptyState";
import { PlotlyChart } from "@/components/PlotlyChart";
import { alpha, runs, VIZ } from "@/lib/viz";

export const GAP_LABEL = "data gap — not treated as an edit";

export function CusumPlot({
  edits, selectedEvent, kind,
}: {
  edits: EditResult;
  selectedEvent: EditEvent | null;
  kind: DataKind;
}): JSX.Element {
  const series = edits.series;

  if (!series || series.t_s.length === 0) {
    return (
      <Card title="Residual & CUSUM" right={<DataKindBadge kind={kind} />}>
        <EmptyState title="No detector series available." />
      </Card>
    );
  }

  const configH = edits.config["cusum_h"];
  const h = typeof configH === "number" && configH > 0 ? configH : 5;
  const hasPhase = series.phase_residual_z !== null && series.phase_t_s !== null;

  const domains = hasPhase
    ? { residual: [0.64, 1], cusum: [0.33, 0.6], phase: [0, 0.29] }
    : { residual: [0.56, 1], cusum: [0, 0.5], phase: null };

  const data: PlotDatum[] = [
    {
      type: "scatter", mode: "lines", name: "residual z",
      x: series.t_s, y: series.residual_z,
      xaxis: "x", yaxis: "y", connectgaps: false,
      line: { color: VIZ.blue, width: 1.2 },
      hovertemplate: "t=%{x:.1f} s<br>z=%{y:.2f}<extra>residual</extra>",
    },
    {
      type: "scatter", mode: "lines", name: "CUSUM +",
      x: series.t_s, y: series.cusum_pos,
      xaxis: "x", yaxis: "y2", connectgaps: false,
      line: { color: VIZ.amber, width: 1.8 },
      hovertemplate: "t=%{x:.1f} s<br>CUSUM+=%{y:.2f}<extra></extra>",
    },
    {
      type: "scatter", mode: "lines", name: "CUSUM −",
      x: series.t_s, y: series.cusum_neg,
      xaxis: "x", yaxis: "y2", connectgaps: false,
      line: { color: VIZ.violet, width: 1.8 },
      hovertemplate: "t=%{x:.1f} s<br>CUSUM−=%{y:.2f}<extra></extra>",
    },
  ];
  if (hasPhase) {
    data.push({
      type: "scatter", mode: "lines", name: "phase residual z",
      x: series.phase_t_s, y: series.phase_residual_z,
      xaxis: "x", yaxis: "y3", connectgaps: false,
      line: { color: VIZ.green, width: 1.2 },
      hovertemplate: "t=%{x:.1f} s<br>phase z=%{y:.2f}<extra></extra>",
    });
  }

  const shapes: PlotLayout[] = [];
  const annotations: PlotLayout[] = [];

  // Invalid runs are data gaps, explicitly not edit evidence.
  const gapMask = series.residual_z.map((v) => v === null);
  const gapRuns = runs(gapMask);
  for (const g of gapRuns.slice(0, 12)) {
    const x0 = series.t_s[g.start];
    const x1 = series.t_s[g.end];
    shapes.push({
      type: "rect", xref: "x", yref: "paper", x0, x1, y0: 0, y1: 1,
      fillcolor: alpha(VIZ.muted, 0.18), line: { width: 0 }, layer: "below",
    });
    annotations.push({
      x: (x0 + x1) / 2, y: 1.02, xref: "x", yref: "paper",
      text: "data gap", showarrow: false, font: { size: 9, color: VIZ.muted },
    });
  }

  if (selectedEvent) {
    shapes.push({
      type: "rect", xref: "x", yref: "paper",
      x0: selectedEvent.time_start_s, x1: selectedEvent.time_end_s, y0: 0, y1: 1,
      fillcolor: alpha(VIZ.cyan, 0.16), line: { color: VIZ.cyan, width: 1 },
    });
  }

  for (const level of [h, -h]) {
    shapes.push({
      type: "line", xref: "x", yref: "y2",
      x0: series.t_s[0], x1: series.t_s[series.t_s.length - 1], y0: level, y1: level,
      line: { color: VIZ.red, width: 1.2, dash: "dash" },
    });
  }

  const layout: PlotLayout = {
    margin: { l: 56, r: 16, t: 28, b: 40 },
    xaxis: { title: "Time from audio start (s)", anchor: hasPhase ? "y3" : "y2" },
    yaxis: { title: "residual z", domain: domains.residual },
    yaxis2: { title: "CUSUM", domain: domains.cusum, anchor: "x" },
    shapes,
    annotations,
    hovermode: "x unified",
    legend: { orientation: "h", y: -0.16 },
  };
  if (domains.phase) {
    layout.yaxis3 = { title: "phase z", domain: domains.phase, anchor: "x" };
  }

  return (
    <Card title="Residual & CUSUM" accent="info" right={<DataKindBadge kind={kind} />}>
      <div className="mb-2 flex flex-wrap items-center gap-2 text-[11px]">
        <span className="rounded-full border border-bad/50 px-2 py-0.5 font-mono text-bad">
          threshold h = ±{h}
        </span>
        <span className="inline-flex items-center gap-1.5 rounded-full border border-border px-2 py-0.5 text-muted">
          <span aria-hidden className="h-2 w-2 rounded" style={{ background: alpha(VIZ.muted, 0.4) }} />
          {GAP_LABEL}
        </span>
        {selectedEvent && (
          <span className="rounded-full border border-accent/60 bg-accent/10 px-2 py-0.5 font-mono text-accent">
            {selectedEvent.event_id} · {selectedEvent.time_start_s.toFixed(1)}–{selectedEvent.time_end_s.toFixed(1)} s
          </span>
        )}
      </div>
      <PlotlyChart testId="cusum-plot" height={hasPhase ? 460 : 380} data={data} layout={layout} />
    </Card>
  );
}
