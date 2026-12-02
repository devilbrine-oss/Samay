"use client";
import type { PlotDatum, PlotLayout } from "react-plotly.js/factory";
import type { DataKind, MatchResult } from "@/lib/schemas";
import { Card } from "@/components/Card";
import { DataKindBadge } from "@/components/DataKindBadge";
import { EmptyState } from "@/components/EmptyState";
import { PlotlyChart } from "@/components/PlotlyChart";
import { alpha, peakBand, VIZ } from "@/lib/viz";

function claimedLagOf(match: MatchResult, bestLag: number | null): number | null {
  const claimed = match.claimed_interval_utc;
  const candidate = match.candidate_interval_utc;
  if (!claimed || !candidate || bestLag === null) return null;
  const a = Date.parse(claimed[0]);
  const b = Date.parse(candidate[0]);
  if (!Number.isFinite(a) || !Number.isFinite(b)) return null;
  return bestLag + (a - b) / 1000;
}

function utcTicks(
  match: MatchResult, bestLag: number | null, lags: readonly number[],
): { tickvals: number[]; ticktext: string[] } | null {
  let baseMs: number | null = null;
  let baseLag = 0;
  if (match.candidate_interval_utc && bestLag !== null) {
    baseMs = Date.parse(match.candidate_interval_utc[0]);
    baseLag = bestLag;
  } else if (match.search_start_utc) {
    baseMs = Date.parse(match.search_start_utc);
  }
  if (baseMs === null || !Number.isFinite(baseMs) || lags.length < 2) return null;
  const first = lags[0];
  const last = lags[lags.length - 1];
  const tickvals = [0, 1, 2, 3, 4].map((i) => first + ((last - first) * i) / 4);
  const ticktext = tickvals.map((l) => {
    const d = new Date(baseMs + (l - baseLag) * 1000);
    return d.toISOString().slice(11, 19);
  });
  return { tickvals, ticktext };
}

export function CorrelationPlot({
  match, kind, selectedLagS,
}: {
  match: MatchResult;
  kind: DataKind;
  selectedLagS?: number | null;
}): JSX.Element {
  const curve = match.correlation_curve;
  const bestLag = match.candidates[0]?.lag_s ?? null;
  const claimedLag = claimedLagOf(match, bestLag);

  if (!curve || curve.lags_s.length === 0) {
    return (
      <Card bare title="Correlation vs lag" right={<DataKindBadge kind={kind} />}>
        <EmptyState title="No correlation curve.">
          {match.searched ? "The search produced no curve." : "The reference search was not run."}
        </EmptyState>
      </Card>
    );
  }

  const band = peakBand(curve.lags_s, curve.rho, 0.05);
  const ticks = utcTicks(match, bestLag, curve.lags_s);

  const shapes: PlotLayout[] = [];
  if (band) {
    shapes.push({
      type: "rect", xref: "x", yref: "paper",
      x0: band.x0, x1: band.x1, y0: 0, y1: 1,
      fillcolor: alpha(VIZ.cyan, 0.12), line: { width: 0 }, layer: "below",
    });
  }
  if (bestLag !== null) {
    shapes.push({
      type: "line", xref: "x", yref: "paper",
      x0: bestLag, x1: bestLag, y0: 0, y1: 1,
      line: { color: VIZ.cyan, width: 1.6 },
    });
  }
  if (claimedLag !== null) {
    shapes.push({
      type: "line", xref: "x", yref: "paper",
      x0: claimedLag, x1: claimedLag, y0: 0, y1: 1,
      line: { color: VIZ.amber, width: 1.6, dash: "dash" },
    });
  }
  if (selectedLagS !== null && selectedLagS !== undefined && selectedLagS !== bestLag) {
    shapes.push({
      type: "line", xref: "x", yref: "paper",
      x0: selectedLagS, x1: selectedLagS, y0: 0, y1: 1,
      line: { color: VIZ.violet, width: 1.4, dash: "dot" },
    });
  }

  const top = match.candidates.slice(0, 5);
  const data: PlotDatum[] = [
    {
      type: "scatter",
      mode: "lines",
      name: "ρ(lag)",
      x: curve.lags_s,
      y: curve.rho,
      connectgaps: false,
      line: { color: VIZ.muted, width: 1.3 },
      hovertemplate: "lag=%{x:.1f} s<br>ρ=%{y:.4f}<extra></extra>",
    },
  ];
  if (top.length > 0) {
    data.push({
      type: "scatter",
      mode: "markers+text",
      name: "candidates",
      x: top.map((c) => c.lag_s),
      y: top.map((c) => c.correlation),
      text: top.map((c) => String(c.rank)),
      textposition: "top center",
      textfont: { color: VIZ.ink, size: 11 },
      marker: { color: VIZ.amber, size: 9, line: { color: VIZ.panel, width: 1 } },
      hovertemplate: "rank %{text}<br>lag=%{x:.1f} s<br>ρ=%{y:.4f}<extra></extra>",
    });
  }

  const xaxis: PlotLayout = { title: "Lag (s)" };
  const layout: PlotLayout = { xaxis, yaxis: { title: "ρ" }, shapes, hovermode: "closest" };
  if (ticks) {
    layout.xaxis2 = {
      overlaying: "x", side: "top", showgrid: false, zeroline: false,
      tickvals: ticks.tickvals, ticktext: ticks.ticktext,
      tickfont: { size: 9, color: VIZ.muted }, title: { text: "UTC start", font: { size: 9 } },
    };
    layout.margin = { l: 56, r: 16, t: 44, b: 40 };
  }

  return (
    <Card bare title="Correlation vs lag" accent="accent" right={<DataKindBadge kind={kind} />}>
      <div className="mb-2 flex flex-wrap items-center gap-2 text-xs">
        <span className="inline-flex items-center gap-1.5 rounded-full border border-border px-2 py-0.5 text-muted">
          <span aria-hidden className="h-2 w-2 rounded-full" style={{ background: VIZ.cyan }} />
          Best lag {bestLag === null ? "—" : `${bestLag.toFixed(1)} s`}
        </span>
        {claimedLag !== null && (
          <span
            data-testid="claimed-lag-legend"
            className="inline-flex items-center gap-1.5 rounded-full border border-warn px-2 py-0.5 text-warn"
          >
            <span aria-hidden className="h-2 w-2 rounded-full" style={{ background: VIZ.amber }} />
            Claimed lag {claimedLag.toFixed(1)} s
          </span>
        )}
        {band && (
          <span className="inline-flex items-center gap-1.5 rounded-full border border-border px-2 py-0.5 text-muted">
            Peak width (ρ within 0.05): {(band.x1 - band.x0).toFixed(1)} s
          </span>
        )}
      </div>
      <PlotlyChart testId="correlation-plot" height={320} data={data} layout={layout} />
    </Card>
  );
}
