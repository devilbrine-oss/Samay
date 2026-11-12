"use client";
import type { TraceModel } from "@/lib/schemas";
import { Card } from "@/components/Card";
import { DataKindBadge } from "@/components/DataKindBadge";
import { PlotlyChart } from "@/components/PlotlyChart";
import { VIZ } from "@/lib/viz";

export function WindowQualityStrip({ trace }: { trace: TraceModel }): JSX.Element {
  const xRange =
    trace.t_s.length > 0
      ? [trace.t_s[0] - trace.step_s / 2, trace.t_s[trace.t_s.length - 1] + trace.step_s / 2]
      : undefined;

  return (
    <Card
      title="Per-window quality"
      right={<DataKindBadge kind={trace.data_kind} />}
      className="!p-3"
    >
      <PlotlyChart
        testId="window-quality-strip"
        height={92}
        data={[
          {
            type: "heatmap",
            x: trace.t_s,
            y: [0],
            z: [trace.quality.map((q) => (q === null ? null : Math.max(0, Math.min(1, q))))],
            zmin: 0,
            zmax: 1,
            colorscale: [
              [0, VIZ.red],
              [0.3, VIZ.amber],
              [0.65, VIZ.amber],
              [1, VIZ.green],
            ],
            showscale: true,
            colorbar: { title: "q", thickness: 8, len: 0.9, outlinewidth: 0, tickfont: { size: 9 } },
            hovertemplate: "t=%{x:.2f} s<br>quality=%{z:.2f}<extra></extra>",
          },
        ]}
        layout={{
          margin: { l: 56, r: 16, t: 4, b: 28 },
          xaxis: { title: "Time from audio start (s)", range: xRange },
          yaxis: { visible: false, fixedrange: true },
          showlegend: false,
        }}
      />
      <div className="mt-1 flex justify-between text-[10px] text-muted">
        <span className="text-bad">0 · weak</span>
        <span className="text-warn">0.3</span>
        <span className="text-ok">1 · strong</span>
      </div>
    </Card>
  );
}
