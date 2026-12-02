"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import type { PlotDatum } from "react-plotly.js/factory";
import { getReferenceTrace, ApiError } from "@/lib/api";
import type { ExtractionResult, MatchResult, ReferenceResult } from "@/lib/schemas";
import { Card } from "@/components/Card";
import { DataKindBadge } from "@/components/DataKindBadge";
import { EmptyState } from "@/components/EmptyState";
import { ErrorState } from "@/components/ErrorState";
import { PlotlyChart } from "@/components/PlotlyChart";
import { ChartSkeleton } from "@/components/Skeleton";
import { fmtNullable } from "@/lib/format";
import { meanStd, VIZ } from "@/lib/viz";
import { useT } from "@/lib/i18n";

const WINDOW_PAD_S = 300; // ± 5 minutes

function isoMinus(iso: string, seconds: number): string {
  return new Date(Date.parse(iso) - seconds * 1000).toISOString();
}
function isoPlus(iso: string, seconds: number): string {
  return new Date(Date.parse(iso) + seconds * 1000).toISOString();
}

export function OverlayPlot({
  match, extraction, selectedLagS,
}: {
  match: MatchResult;
  extraction: ExtractionResult | null;
  selectedLagS: number | null;
}): JSX.Element {
  const { t } = useT();
  const [reference, setReference] = useState<ReferenceResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [standardise, setStandardise] = useState(false);
  const [attempt, setAttempt] = useState(0);

  const best = match.candidates[0] ?? null;
  const durationS = extraction?.audio.duration_s ?? 0;

  const window = useMemo(() => {
    const start = best?.start_utc ?? match.candidate_interval_utc?.[0] ?? null;
    if (!start) return { start: undefined, end: undefined, anchor: null as string | null };
    const end = best?.end_utc ?? isoPlus(start, durationS);
    return { start: isoMinus(start, WINDOW_PAD_S), end: isoPlus(end, WINDOW_PAD_S), anchor: start };
  }, [best?.start_utc, best?.end_utc, match.candidate_interval_utc, durationS]);

  const load = useCallback((signal?: AbortSignal): void => {
    setLoading(true);
    setError(null);
    getReferenceTrace(match.reference_session_id ?? "latest", window.start, window.end, signal)
      .then((r) => { if (!signal?.aborted) setReference(r); })
      .catch((e: unknown) => {
        if (signal?.aborted) return;
        setError(e instanceof ApiError ? `${e.code}: ${e.message}` : "Could not load the reference window");
      })
      .finally(() => { if (!signal?.aborted) setLoading(false); });
  }, [match.reference_session_id, window.start, window.end]);

  useEffect(() => {
    const ctrl = new AbortController();
    load(ctrl.signal);
    return () => ctrl.abort();
  }, [load, attempt]);

  const fused = extraction?.fused ?? null;
  const lag = selectedLagS ?? best?.lag_s ?? 0;

  // Reference-relative offset of the audio start, when both clocks are known.
  const audioOffsetS = useMemo(() => {
    const t0 = reference?.trace.t0_utc;
    if (!t0 || !window.anchor) return 0;
    const d = (Date.parse(window.anchor) - Date.parse(t0)) / 1000;
    return Number.isFinite(d) ? d : 0;
  }, [reference?.trace.t0_utc, window.anchor]);

  const kind = reference?.data_kind ?? extraction?.audio.data_kind ?? "measured";

  if (!match.searched) {
    return (
      <Card title={t("matching.section.overlay")} right={<DataKindBadge kind={kind} />}>
        <EmptyState title="Reference search was not run.">
          The quality gate or a missing reference prevented the search, so there is no alignment to overlay.
        </EmptyState>
      </Card>
    );
  }

  if (error) {
    return (
      <Card title={t("matching.section.overlay")} right={<DataKindBadge kind={kind} />}>
        <ErrorState message={error} onRetry={() => setAttempt((a) => a + 1)} />
      </Card>
    );
  }

  if (loading || !reference) {
    return (
      <Card title={t("matching.section.overlay")} right={<DataKindBadge kind={kind} />}>
        <ChartSkeleton />
      </Card>
    );
  }

  if (!fused) {
    return (
      <Card title={t("matching.section.overlay")} right={<DataKindBadge kind={kind} />}>
        <EmptyState title="No fused audio trace available." />
      </Card>
    );
  }

  const refValid = reference.trace.freq_hz.filter((f): f is number => f !== null);
  const audValid = fused.freq_hz.filter((f): f is number => f !== null);
  const refStats = meanStd(refValid);
  const audStats = meanStd(audValid);

  const toY = (f: number | null, stats: { mean: number; std: number }): number | null => {
    if (f === null) return null;
    return standardise ? (f - stats.mean) / stats.std : (f - 50) * 1000;
  };

  const data: PlotDatum[] = [
    {
      type: "scatter",
      mode: "lines",
      name: "reference",
      x: reference.trace.t_s,
      y: reference.trace.freq_hz.map((f) => toY(f, refStats)),
      connectgaps: false,
      // Reference is dotted as well as teal, so the two traces stay apart in print.
      line: { color: VIZ.blue, width: 1.8, dash: "dot" },
      hovertemplate: `ref t=%{x:.2f} s<br>%{y:.3f} ${standardise ? "σ" : "mHz"}<extra></extra>`,
    },
    {
      type: "scatter",
      mode: "lines",
      name: `audio @ lag ${lag.toFixed(1)} s`,
      x: fused.t_s.map((t) => t - lag + audioOffsetS),
      y: fused.freq_hz.map((f) => toY(f, audStats)),
      connectgaps: false,
      line: { color: VIZ.cyan, width: 2.4 },
      hovertemplate: `audio t=%{x:.2f} s<br>%{y:.3f} ${standardise ? "σ" : "mHz"}<extra></extra>`,
    },
  ];

  const selected = match.candidates.find((c) => c.lag_s === selectedLagS) ?? best;

  return (
    <Card
      title={t("matching.section.overlay")}
      accent="info"
      right={
        <span className="flex items-center gap-2">
          <DataKindBadge kind={reference.data_kind} />
          <DataKindBadge kind={fused.data_kind} />
        </span>
      }
    >
      <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-muted">
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={standardise}
            onChange={(e) => setStandardise(e.target.checked)}
            className="h-4 w-4 accent-accent focus-ring"
          />
          Standardise both traces
        </label>
        <span className="font-mono">
          lag <span className="text-accent">{lag.toFixed(1)} s</span>
          {selected && <> · ρ {fmtNullable(selected.correlation, 4)}</>}
        </span>
        <span className="ml-auto">
          Reference window ± 5 min · audio shifted by −lag onto the reference clock
        </span>
      </div>

      <PlotlyChart
        testId="overlay-plot"
        data={data}
        layout={{
          xaxis: { title: "Time (s), reference-relative" },
          yaxis: { title: standardise ? "Standardised (z)" : "Deviation from 50 Hz (mHz)" },
          hovermode: "x unified",
          legend: { orientation: "h", y: -0.24 },
        }}
      />
      <p className="mt-2 text-xs text-muted">
        Select a different candidate below to re-align the audio at that lag. Breaks are invalid windows and
        are never bridged.
      </p>
    </Card>
  );
}
