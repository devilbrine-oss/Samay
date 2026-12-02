"use client";
import type { TraceModel } from "@/lib/schemas";
import { Card } from "@/components/Card";
import { DataKindBadge } from "@/components/DataKindBadge";
import { PlotlyChart } from "@/components/PlotlyChart";
import { InfoTip } from "@/components/InfoTip";
import { useT } from "@/lib/i18n";
import { VIZ } from "@/lib/viz";

export function WindowQualityStrip({ trace }: { trace: TraceModel }): JSX.Element {
  const { t } = useT();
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
            showscale: false,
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
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted">
        <span className="inline-flex items-center gap-1.5">
          <span aria-hidden className="h-2.5 w-3 rounded-sm" style={{ background: VIZ.red }} />
          {t("extract.strip.weak")}
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span aria-hidden className="h-2.5 w-3 rounded-sm" style={{ background: VIZ.amber }} />
          {t("extract.strip.borderline")}
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span aria-hidden className="h-2.5 w-3 rounded-sm" style={{ background: VIZ.green }} />
          {t("extract.strip.strong")}
        </span>
        <span className="inline-flex items-center gap-1.5">
          <InfoTip label={t("extract.strip.tipLabel")} glossary="qualityGate">{t("extract.strip.tip")}</InfoTip>
        </span>
      </div>
    </Card>
  );
}
