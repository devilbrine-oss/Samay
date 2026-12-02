"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { getReferenceTrace, tryGet } from "@/lib/api";
import type { ReferenceResult } from "@/lib/schemas";
import { useT } from "@/lib/i18n";
import { fmtHz, fmtNullable, fmtPpm } from "@/lib/format";
import { VIZ, alpha } from "@/lib/viz";
import { Card } from "@/components/Card";
import { PlotlyChart } from "@/components/PlotlyChart";
import { DataKindBadge } from "@/components/DataKindBadge";
import { PlaceholderBanner } from "@/components/PlaceholderBanner";
import { DeviceCard } from "@/components/live/DeviceCard";
import { SkeletonCard } from "@/components/Skeleton";

export default function LivePage(): JSX.Element {
  const { t } = useT();
  const [ref, setRef] = useState<ReferenceResult | null>(null);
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

  // Poll every 5 s ONLY when the data kind is live and not paused.
  useEffect(() => {
    if (paused || ref?.data_kind !== "live") return;
    const ctrl = new AbortController();
    timer.current = setTimeout(() => load(ctrl.signal), 5000);
    return () => { ctrl.abort(); if (timer.current) clearTimeout(timer.current); };
  }, [paused, ref, load]);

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
  const gapShapes = (ref?.health.gaps ?? []).map((g) => ({
    type: "rect", xref: "x", yref: "paper", x0: g.start_s, x1: g.end_s, y0: 0, y1: 1,
    fillcolor: alpha(VIZ.red, 0.12), line: { width: 0 },
  }));
  const fsDiffPpm = ref?.health.fs_nominal_hz && ref.health.fs_est_hz
    ? ((ref.health.fs_est_hz - ref.health.fs_nominal_hz) / ref.health.fs_nominal_hz) * 1e6
    : null;

  return (
    <div className="space-y-4">
      <PlaceholderBanner kind={ref?.data_kind} />
      <DeviceCard />
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold text-text">{t("nav.live")}</h1>
        {ref && <DataKindBadge kind={ref.data_kind} />}
        <label className="flex items-center gap-2 text-sm text-muted">
          <input type="checkbox" checked={deviation} onChange={(e) => setDeviation(e.target.checked)} className="h-4 w-4 accent-accent focus-ring" />
          {t("live.deviation")}
        </label>
        <button type="button" onClick={() => setPaused((p) => !p)} className="min-h-[40px] rounded border border-input px-4 text-sm text-muted hover:text-text focus-ring">
          {paused ? t("common.resume") : t("common.pause")}
        </button>
        <button type="button" onClick={exportJson} disabled={!ref} className="min-h-[40px] rounded border border-accent px-4 text-sm text-accent focus-ring disabled:opacity-40">
          {t("common.export")}
        </button>
      </div>

      {!ref ? <SkeletonCard /> : (
        <>
          <Card title={deviation ? "Deviation (mHz)" : "Frequency (Hz)"}>
            <PlotlyChart testId="live-trace" height={300}
              data={[{ type: "scatter", mode: "lines", x: ref.trace.t_s, y, connectgaps: false, line: { color: VIZ.cyan, width: 1.5 } }]}
              layout={{
                yaxis: deviation ? { title: "mHz" } : { title: "Hz", range: [49.9, 50.1] },
                xaxis: { title: "s" }, shapes: gapShapes,
              }}
            />
          </Card>
          <Card title={t("live.estimatorDiff")}>
            <PlotlyChart testId="live-diff" height={200}
              data={[{ type: "scatter", mode: "lines", x: ref.trace.t_s, y: diff, connectgaps: false, line: { color: VIZ.blue, width: 1.5 } }]}
              layout={{ yaxis: { title: "mHz" }, xaxis: { title: "s" } }}
            />
          </Card>
          <Card title={t("live.health")}>
            <table className="w-full text-sm">
              <tbody className="divide-y divide-border">
                <tr><td className="py-1 text-muted">Blocks</td><td className="text-right font-mono tabular-nums">{ref.health.n_blocks}</td></tr>
                <tr><td className="py-1 text-muted">Gaps</td><td className="text-right font-mono text-xs">{ref.health.gaps.map((g) => `${g.start_s}–${g.end_s}s`).join(", ") || "—"}</td></tr>
                <tr><td className="py-1 text-muted">Resets</td><td className="text-right font-mono tabular-nums">{ref.health.resets}</td></tr>
                <tr><td className="py-1 text-muted">fs nominal / est</td><td className="text-right font-mono tabular-nums">{fmtHz(ref.health.fs_nominal_hz, 2)} / {fmtHz(ref.health.fs_est_hz, 2)} ({fmtPpm(fsDiffPpm)})</td></tr>
                <tr><td className="py-1 text-muted">{t("live.estimatorDisagreement")}</td><td className="text-right font-mono tabular-nums">{fmtNullable(ref.health.estimator_disagreement_rms_mhz, 1)} mHz</td></tr>
                <tr><td className="py-1 text-muted">{t("common.precision")}</td><td className="text-right">{ref.precision_claim === "not_validated" ? t("common.notValidated") : t("common.validated")}</td></tr>
                <tr><td className="py-1 text-muted">Clock uncertainty</td><td className="text-right font-mono tabular-nums">{fmtNullable(ref.health.clock_uncertainty_ms, 0)} ms</td></tr>
                <tr><td className="py-1 text-muted">Time mapping</td><td className="text-right font-mono text-xs">{ref.health.time_mapping_method ?? "—"}</td></tr>
                <tr><td className="py-1 text-muted">Clip ratio</td><td className="text-right font-mono tabular-nums">{fmtNullable(ref.health.clip_ratio, 4)}</td></tr>
              </tbody>
            </table>
          </Card>
        </>
      )}
    </div>
  );
}
