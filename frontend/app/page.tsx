"use client";
import { useEffect, useState } from "react";
import { getReferenceTrace, getFinal, tryGet } from "@/lib/api";
import type { FinalResult, ReferenceResult } from "@/lib/schemas";
import { useAnalysis } from "@/lib/useAnalysis";
import { readRecentIds } from "@/lib/useAnalysis";
import { useT } from "@/lib/i18n";
import { fmtHz, fmtNullable, formatUtc } from "@/lib/format";
import { VIZ } from "@/lib/viz";
import { Stat } from "@/components/Stat";
import { Card } from "@/components/Card";
import { StatusBadge } from "@/components/StatusBadge";
import { DataKindBadge } from "@/components/DataKindBadge";
import { PlotlyChart } from "@/components/PlotlyChart";
import { LimitationsPanel } from "@/components/LimitationsPanel";
import { PlaceholderBanner } from "@/components/PlaceholderBanner";
import { SkeletonCard } from "@/components/Skeleton";
import { HybridDetectionPanel } from "@/components/HybridDetectionPanel";

export default function OverviewPage(): JSX.Element {
  const { t } = useT();
  const { final, job } = useAnalysis();
  const [ref, setRef] = useState<ReferenceResult | null>(null);
  const [recent, setRecent] = useState<FinalResult[]>([]);

  useEffect(() => {
    const ctrl = new AbortController();
    tryGet(() => getReferenceTrace("latest", undefined, undefined, ctrl.signal)).then((r) => {
      if (!ctrl.signal.aborted) setRef(r);
    }).catch(() => undefined);
    const ids = readRecentIds();
    void Promise.all(ids.map((id) => tryGet(() => getFinal(id, ctrl.signal)))).then((rows) => {
      if (!ctrl.signal.aborted) setRecent(rows.filter((r): r is FinalResult => r !== null));
    });
    return () => ctrl.abort();
  }, []);

  const lastFreq = ref?.trace.freq_hz.filter((f): f is number => f !== null).at(-1) ?? null;
  const limitations = [
    ...(final?.limitations ?? []),
    ...(ref?.health.warnings ?? []),
    "Timestamp uncertainty is uncalibrated.",
  ];

  return (
    <div className="space-y-4">
      <PlaceholderBanner kind={ref?.data_kind} />
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Stat label="Reference status" value={ref ? (ref.health.passed ? "OK" : "CHECK") : "—"}
          accent={ref?.health.passed ? "ok" : "warn"} sub={ref ? <DataKindBadge kind={ref.data_kind} /> : undefined} />
        <Stat label="Last frequency" value={fmtHz(lastFreq, 4)} sub={ref ? formatUtc(ref.trace.t0_utc) : undefined} />
        <Stat label="Estimator disagreement" value={`${fmtNullable(ref?.health.estimator_disagreement_rms_mhz, 1)} mHz`}
          sub={`${t("common.precision")}: ${ref?.precision_claim === "not_validated" ? t("common.notValidated") : t("common.validated")}`} />
        <Stat label="Active examination" value={job?.state ?? "idle"}
          sub={final ? <StatusBadge status={final.status} /> : undefined} />
      </div>

      <Card title="Reference trace (illustrative)" right={ref ? <DataKindBadge kind={ref.data_kind} /> : undefined}>
        {!ref ? <SkeletonCard /> : (
          <PlotlyChart
            testId="overview-reference"
            data={[{
              type: "scatter", mode: "lines", name: "f₀ (Hz)",
              x: ref.trace.t_s, y: ref.trace.freq_hz, connectgaps: false,
              line: { color: VIZ.cyan, width: 1.5 },
            }]}
            layout={{ yaxis: { title: "Hz", range: [49.9, 50.1] }, xaxis: { title: "s" } }}
          />
        )}
      </Card>

      <HybridDetectionPanel />

      <Card title={t("common.recent")}>
        {recent.length === 0 ? <div className="text-sm text-muted">{t("common.none")}</div> : (
          <table className="w-full text-sm">
            <thead><tr className="text-left text-xs uppercase text-muted">
              <th className="py-1">ID</th><th>Status</th><th>Data kind</th><th className="text-right">Created (UTC)</th>
            </tr></thead>
            <tbody>
              {recent.map((r) => (
                <tr key={r.analysis_id} className="border-t border-border">
                  <td className="py-2 font-mono text-xs">{r.analysis_id}</td>
                  <td><StatusBadge status={r.status} /></td>
                  <td><DataKindBadge kind={r.data_provenance.audio} /></td>
                  <td className="text-right font-mono text-xs tabular-nums text-muted">{formatUtc(r.created_utc)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>

      <LimitationsPanel items={limitations} defaultOpen />
    </div>
  );
}
