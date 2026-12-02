"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { getReferenceTrace, tryGet } from "@/lib/api";
import type { ReferenceLatest, ReferenceResult } from "@/lib/schemas";
import { useT } from "@/lib/i18n";
import { fmtHz, fmtNullable, fmtPpm } from "@/lib/format";
import { VIZ, alpha } from "@/lib/viz";
import { Card } from "@/components/Card";
import { PlotlyChart } from "@/components/PlotlyChart";
import { DataKindBadge } from "@/components/DataKindBadge";
import { PlaceholderBanner } from "@/components/PlaceholderBanner";
import { DeviceCard } from "@/components/live/DeviceCard";
import { ChartSkeleton } from "@/components/Skeleton";

function lastValue(values: readonly (number | null)[]): number | null {
  for (let i = values.length - 1; i >= 0; i -= 1) {
    const v = values[i];
    if (v !== null) return v;
  }
  return null;
}

function Tile({ label, value, sub }: { label: string; value: string; sub?: string }): JSX.Element {
  return (
    <div className="rounded border border-border bg-panel-2 px-3 py-2">
      <div className="text-xs text-muted">{label}</div>
      <div className="mt-0.5 font-mono text-lg tabular-nums text-text">{value}</div>
      {sub && <div className="font-mono text-xs text-muted">{sub}</div>}
    </div>
  );
}

export default function LivePage(): JSX.Element {
  const { t } = useT();
  const [ref, setRef] = useState<ReferenceResult | null>(null);
  const [latest, setLatest] = useState<ReferenceLatest | null>(null);
  const [liveHistory, setLiveHistory] = useState<Array<{ t_s: number; freq_hz: number }>>([]);
  const liveStartRef = useRef<number | null>(null);
  const [deviation, setDeviation] = useState(false);
  const [paused, setPaused] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const load = useCallback((signal?: AbortSignal): void => {
    tryGet(() => getReferenceTrace("latest", undefined, undefined, signal)).then((r) => {
      if (r && !signal?.aborted) setRef(r);
    }).catch(() => undefined);
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    load(ctrl.signal);
    return () => ctrl.abort();
  }, [load]);

  // Append live scalar readings into a rolling buffer so the chart plots while streaming.
  useEffect(() => {
    if (paused || latest?.frequency_hz === null || latest?.frequency_hz === undefined) return;
    const now = Date.now();
    if (liveStartRef.current === null) liveStartRef.current = now;
    const t_s = (now - liveStartRef.current) / 1000;
    const freq_hz = latest.frequency_hz;
    setLiveHistory((prev) => {
      const last = prev[prev.length - 1];
      if (last && Math.abs(t_s - last.t_s) < 0.4) return prev;
      const next = [...prev, { t_s, freq_hz }];
      return next.length > 180 ? next.slice(next.length - 180) : next;
    });
  }, [latest, paused]);

  // Poll processed trace every 5 s while live/measured and not paused.
  useEffect(() => {
    if (paused) return;
    if (ref?.data_kind !== "live" && latest?.frequency_hz === null) return;
    const ctrl = new AbortController();
    timer.current = setTimeout(() => load(ctrl.signal), 5000);
    return () => { ctrl.abort(); if (timer.current) clearTimeout(timer.current); };
  }, [paused, ref, latest, load]);

  const exportJson = (): void => {
    if (!ref) return;
    const blob = new Blob([JSON.stringify(ref, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${ref.session_id}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const y = ref ? ref.trace.freq_hz.map((f) => (f === null ? null : deviation ? (f - 50) * 1000 : f)) : [];
  const diff = ref && ref.trace_estimator_b
    ? ref.trace.freq_hz.map((f, i) => {
        const b = ref.trace_estimator_b?.freq_hz[i];
        return f === null || b === null || b === undefined ? null : (f - b) * 1000;
      })
    : [];
  // Gap shading: the bad colour from the shared palette at low opacity.
  const gapShapes = (ref?.health.gaps ?? []).map((g) => ({
    type: "rect", xref: "x", yref: "paper", x0: g.start_s, x1: g.end_s, y0: 0, y1: 1,
    fillcolor: alpha(VIZ.red, 0.12), line: { width: 0 },
  }));
  const fsDiffPpm = ref?.health.fs_nominal_hz && ref.health.fs_est_hz
    ? ((ref.health.fs_est_hz - ref.health.fs_nominal_hz) / ref.health.fs_nominal_hz) * 1e6
    : null;

  const reading = latest?.frequency_hz ?? null;
  const displayHz = reading ?? (ref ? lastValue(ref.trace.freq_hz) : null);
  const devMhz = displayHz === null ? null : (displayHz - 50) * 1000;
  const warnings = ref?.health.warnings ?? [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-text">{t("nav.live")}</h1>
          <p className="text-sm text-muted">{t("live.subtitle")}</p>
        </div>
        {ref && <DataKindBadge kind={ref.data_kind} />}
      </div>

      <PlaceholderBanner kind={ref?.data_kind} />

      <DeviceCard onReading={setLatest} />

      <Card>
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div data-testid="hero-reading">
            <div className="text-xs uppercase tracking-[0.14em] text-muted">{t("live.latest")}</div>
            <div className="font-mono text-4xl tabular-nums text-text">
              {displayHz === null ? "—" : `${displayHz.toFixed(4)} Hz`}
            </div>
            <div className="font-mono text-sm text-muted">
              {devMhz === null
                ? t("live.noReading")
                : `${t("live.hero.deviation")} ${devMhz >= 0 ? "+" : ""}${devMhz.toFixed(1)} mHz`}
            </div>
            {latest && reading === null && latest.note && (
              <p className="mt-1 text-xs text-muted">{latest.note}</p>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div role="group" aria-label={t("live.chart.mode")} className="inline-flex overflow-hidden rounded border border-input text-sm">
              <button
                type="button"
                aria-pressed={!deviation}
                onClick={() => setDeviation(false)}
                className={`min-h-[40px] px-3 transition-colors focus-ring ${!deviation ? "bg-accent font-semibold text-bg" : "text-muted hover:text-text"}`}
              >
                {t("live.mode.freq")}
              </button>
              <button
                type="button"
                aria-pressed={deviation}
                onClick={() => setDeviation(true)}
                className={`min-h-[40px] px-3 transition-colors focus-ring ${deviation ? "bg-accent font-semibold text-bg" : "text-muted hover:text-text"}`}
              >
                {t("live.mode.dev")}
              </button>
            </div>
            <button type="button" onClick={() => setPaused((p) => !p)} className="min-h-[40px] rounded border border-input px-4 text-sm text-muted hover:text-text focus-ring">
              {paused ? t("common.resume") : t("common.pause")}
            </button>
            <button type="button" onClick={exportJson} disabled={!ref} className="min-h-[40px] rounded border border-accent px-4 text-sm text-accent focus-ring disabled:opacity-40">
              {t("common.export")}
            </button>
          </div>
        </div>
      </Card>

      {!ref && liveHistory.length === 0 ? <ChartSkeleton /> : !ref ? (
        <Card title={deviation ? t("live.mode.dev") : t("live.mode.freq")}>
          <PlotlyChart testId="live-trace"
            data={[{
              type: "scatter",
              mode: "lines+markers",
              name: "live",
              x: liveHistory.map((p) => p.t_s),
              y: liveHistory.map((p) => (deviation ? (p.freq_hz - 50) * 1000 : p.freq_hz)),
              line: { color: VIZ.cyan, width: 1.8 },
              marker: { size: 4, color: VIZ.cyan },
              hovertemplate: deviation
                ? "t=%{x:.1f} s<br>deviation=%{y:.1f} mHz<extra></extra>"
                : "t=%{x:.1f} s<br>f=%{y:.4f} Hz<extra></extra>",
            }]}
            layout={{
              yaxis: deviation ? { title: "mHz" } : { title: "Hz" },
              xaxis: { title: "Elapsed (s)" },
            }}
          />
          <p className="mt-1 text-xs text-muted">
            Streaming live readings every 2 s. Click Stop on the device above to process and save the full session trace.
          </p>
        </Card>
      ) : (
        <>
          <Card title={deviation ? t("live.mode.dev") : t("live.mode.freq")}>
            <PlotlyChart testId="live-trace"
              data={[{ type: "scatter", mode: "lines", name: "reference", x: ref.trace.t_s, y, connectgaps: false, line: { color: VIZ.cyan, width: 1.5 }, hovertemplate: deviation ? "t=%{x:.1f} s<br>deviation=%{y:.1f} mHz<extra></extra>" : "t=%{x:.1f} s<br>f=%{y:.4f} Hz<extra></extra>" }]}
              layout={{
                yaxis: deviation ? { title: "mHz" } : { title: "Hz", range: [49.9, 50.1] },
                xaxis: { title: "Time (s)" }, shapes: gapShapes,
              }}
            />
            <p className="mt-1 text-xs text-muted">{t("live.gapNote")}</p>
          </Card>

          <Card title={t("live.estimatorDiff")}>
            <PlotlyChart testId="live-diff"
              data={[{ type: "scatter", mode: "lines", name: "A − B", x: ref.trace.t_s, y: diff, connectgaps: false, line: { color: VIZ.graphite, width: 1.5, dash: "dash" }, hovertemplate: "t=%{x:.1f} s<br>A−B=%{y:.1f} mHz<extra></extra>" }]}
              layout={{ yaxis: { title: "Estimator difference (mHz)" }, xaxis: { title: "Time (s)" } }}
            />
          </Card>

          <Card title={t("live.health")}>
            <div className="mb-3 flex flex-wrap items-center gap-2">
              <span className={`inline-flex items-center rounded-full border px-3 py-1 text-sm font-semibold ${
                ref.health.passed ? "border-ok bg-ok-soft text-ok" : "border-warn bg-warn-soft text-warn"
              }`}>
                {ref.health.passed ? t("live.health.passed") : t("live.health.failed")}
              </span>
              {warnings.length > 0 && (
                <ul className="flex flex-wrap gap-1.5 text-xs" aria-label={t("live.health.warnings")}>
                  {warnings.map((w) => (
                    <li key={w} className="rounded-full border border-warn bg-warn-soft px-2 py-0.5 text-warn">{w}</li>
                  ))}
                </ul>
              )}
            </div>

            <div className="grid grid-cols-2 gap-2 sm:grid-cols-3">
              <Tile label={t("live.health.blocks")} value={String(ref.health.n_blocks)} />
              <Tile
                label={t("live.health.gaps")}
                value={String(ref.health.gaps.length)}
                sub={ref.health.gaps.length > 0
                  ? ref.health.gaps.map((g) => `${g.start_s}–${g.end_s}s`).join(", ")
                  : undefined}
              />
              <Tile label={t("live.health.resets")} value={String(ref.health.resets)} />
              <Tile
                label={t("live.health.sampling")}
                value={`${fmtHz(ref.health.fs_nominal_hz, 2)}`}
                sub={`est ${fmtHz(ref.health.fs_est_hz, 2)} · ${fmtPpm(fsDiffPpm)}`}
              />
              <Tile label={t("live.health.clock")} value={`${fmtNullable(ref.health.clock_uncertainty_ms, 0)} ms`} />
              <Tile label={t("live.health.clip")} value={fmtNullable(ref.health.clip_ratio, 4)} />
            </div>

            <details className="mt-3">
              <summary className="min-h-[40px] cursor-pointer select-none py-2 text-sm text-muted focus-ring">
                {t("live.deviceDetails")}
              </summary>
              <dl className="grid grid-cols-1 gap-1 text-sm sm:grid-cols-3">
                <div className="flex justify-between gap-2">
                  <dt className="text-muted">{t("live.estimatorDisagreement")}</dt>
                  <dd className="font-mono tabular-nums">{fmtNullable(ref.health.estimator_disagreement_rms_mhz, 1)} mHz</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-muted">{t("common.precision")}</dt>
                  <dd>{ref.precision_claim === "not_validated" ? t("common.notValidated") : t("common.validated")}</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-muted">Time mapping</dt>
                  <dd className="font-mono text-xs">{ref.health.time_mapping_method ?? "—"}</dd>
                </div>
              </dl>
            </details>
          </Card>
        </>
      )}
    </div>
  );
}
