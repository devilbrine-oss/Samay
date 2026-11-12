"use client";
import type { PlotDatum, PlotLayout } from "react-plotly.js/factory";
import type { DataKind, MatchResult } from "@/lib/schemas";
import { Card } from "@/components/Card";
import { DataKindBadge } from "@/components/DataKindBadge";
import { EmptyState } from "@/components/EmptyState";
import { PlotlyChart } from "@/components/PlotlyChart";
import { fmtNullable } from "@/lib/format";
import { VIZ } from "@/lib/viz";

const BINS = 24;

export const NULL_CAPTION =
  "The observed score is the maximum over all searched lags, so it is compared with the maxima of the null searches, not with single-lag correlations.";

function quantile(sorted: readonly number[], q: number): number | null {
  if (sorted.length === 0) return null;
  const idx = Math.min(sorted.length - 1, Math.max(0, Math.ceil(q * sorted.length) - 1));
  return sorted[idx];
}

export function NullHistogram({ match, kind }: { match: MatchResult; kind: DataKind }): JSX.Element {
  const scores = match.null_scores;
  const curveMax = (match.correlation_curve?.rho ?? []).reduce<number | null>(
    (acc, r) => (r === null ? acc : acc === null || r > acc ? r : acc),
    null,
  );
  const observed = match.best_correlation ?? curveMax;

  if (scores.length === 0 || observed === null) {
    return (
      <Card title="Null distribution" right={<DataKindBadge kind={kind} />}>
        <EmptyState title="Null distribution unavailable.">
          {match.p_value_unavailable_reason ?? "No null replicates were produced for this search."}
        </EmptyState>
        <p className="mt-3 text-[11px] leading-snug text-muted">{NULL_CAPTION}</p>
      </Card>
    );
  }

  const M = match.null_replicates > 0 ? match.null_replicates : scores.length;
  const exceedances = scores.filter((s) => s >= observed).length;
  const p = (1 + exceedances) / (M + 1);

  const configAlpha = match.config["alpha"];
  const alphaLevel = typeof configAlpha === "number" && configAlpha > 0 && configAlpha < 1 ? configAlpha : 0.01;
  const sorted = [...scores].sort((a, b) => a - b);
  const critical = quantile(sorted, 1 - alphaLevel);

  const lo = Math.min(sorted[0], observed) - 0.02;
  const hi = Math.max(sorted[sorted.length - 1], observed) + 0.02;
  const width = (hi - lo) / BINS || 1;
  const counts = new Array<number>(BINS).fill(0);
  for (const s of scores) {
    const i = Math.min(BINS - 1, Math.max(0, Math.floor((s - lo) / width)));
    counts[i] += 1;
  }
  const centres = counts.map((_, i) => lo + (i + 0.5) * width);

  const shapes: PlotLayout[] = [
    {
      type: "line", xref: "x", yref: "paper",
      x0: observed, x1: observed, y0: 0, y1: 1,
      line: { color: VIZ.cyan, width: 2 },
    },
  ];
  if (critical !== null) {
    shapes.push({
      type: "line", xref: "x", yref: "paper",
      x0: critical, x1: critical, y0: 0, y1: 1,
      line: { color: VIZ.amber, width: 1.6, dash: "dash" },
    });
  }

  const data: PlotDatum[] = [
    {
      type: "bar",
      x: centres,
      y: counts,
      width: width * 0.94,
      marker: { color: VIZ.blue, line: { color: VIZ.panel, width: 1 } },
      name: "null maxima",
      hovertemplate: "max ρ ≈ %{x:.3f}<br>replicates=%{y}<extra></extra>",
    },
  ];

  return (
    <Card title="Null distribution — search maxima" accent="info" right={<DataKindBadge kind={kind} />}>
      <div className="mb-2 flex flex-wrap items-center gap-2 text-[11px]">
        <span
          data-testid="observed-marker"
          className="inline-flex items-center gap-1.5 rounded-full border border-accent/60 bg-accent/10 px-2 py-0.5 font-mono text-accent"
        >
          <span aria-hidden className="h-2 w-2 rounded-full" style={{ background: VIZ.cyan }} />
          Observed max ρ = {fmtNullable(observed, 4)}
        </span>
        {critical !== null && (
          <span className="inline-flex items-center gap-1.5 rounded-full border border-warn/50 px-2 py-0.5 font-mono text-warn">
            <span aria-hidden className="h-2 w-2 rounded-full" style={{ background: VIZ.amber }} />
            α = {alphaLevel} quantile = {fmtNullable(critical, 4)}
          </span>
        )}
        <span className="rounded-full border border-border px-2 py-0.5 font-mono text-muted">M = {M}</span>
      </div>

      <PlotlyChart
        testId="null-histogram"
        height={260}
        data={data}
        layout={{ xaxis: { title: "Maximum ρ per null replicate" }, yaxis: { title: "Replicates" }, shapes, showlegend: false }}
      />

      <div className="mt-2 rounded border border-border bg-panel-2/50 px-3 py-2 font-mono text-xs tabular-nums">
        {match.empirical_p_value === null ? (
          <span className="text-warn">
            p-value unavailable — {match.p_value_unavailable_reason ?? "reason not reported"}
          </span>
        ) : (
          <span data-testid="null-p-formula">
            p = (1 + {exceedances}) / ({M} + 1) = <span className="text-accent">{p.toFixed(6)}</span>
            <span className="text-muted"> · reported {fmtNullable(match.empirical_p_value, 6)}</span>
          </span>
        )}
      </div>

      <p className="mt-2 text-[11px] leading-snug text-muted">{NULL_CAPTION}</p>
    </Card>
  );
}
