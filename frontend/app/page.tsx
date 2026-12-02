"use client";
import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { getReferenceLatest, getReferenceTrace, tryGet } from "@/lib/api";
import type { ReferenceLatest, ReferenceResult } from "@/lib/schemas";
import { useAnalysis } from "@/lib/useAnalysis";
import { useRecentCases } from "@/lib/useRecentCases";
import { useT, type TKey } from "@/lib/i18n";
import { fmtHz, formatKathmandu } from "@/lib/format";
import { VIZ } from "@/lib/viz";
import { Card } from "@/components/Card";
import { StatusBadge } from "@/components/StatusBadge";
import { DataKindBadge } from "@/components/DataKindBadge";
import { PlotlyChart } from "@/components/PlotlyChart";
import { ChartSkeleton } from "@/components/Skeleton";

function CheckIcon({ tone = "text-ok" }: { tone?: string }): JSX.Element {
  return (
    <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden className={`shrink-0 ${tone}`}>
      <path d="M3 8.5 6.3 12 13 4.5" />
    </svg>
  );
}

function AlertIcon({ tone = "text-warn" }: { tone?: string }): JSX.Element {
  return (
    <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden className={`shrink-0 ${tone}`}>
      <path d="M8 2.5 14.5 13h-13L8 2.5ZM8 6.5v3.2M8 11.4v.1" />
    </svg>
  );
}

function MinusIcon(): JSX.Element {
  return (
    <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden className="shrink-0 text-muted">
      <path d="M3 8h10" />
    </svg>
  );
}

const HOW_STEPS: TKey[] = ["home.how.1", "home.how.2", "home.how.3", "home.how.4"];
const CAN: TKey[] = ["home.can.1", "home.can.2", "home.can.3"];
const CANNOT: TKey[] = ["home.cannot.1", "home.cannot.2", "home.cannot.3"];

export default function OverviewPage(): JSX.Element {
  const { t } = useT();
  const router = useRouter();
  const { setAnalysisId, final } = useAnalysis();
  const { rows, loading: recentLoading } = useRecentCases(true);
  const [ref, setRef] = useState<ReferenceResult | null>(null);
  const [liveReading, setLiveReading] = useState<ReferenceLatest | null>(null);
  const [liveHistory, setLiveHistory] = useState<Array<{ t_s: number; freq_hz: number }>>([]);
  const liveStartRef = useRef<number | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    tryGet(() => getReferenceTrace("latest", undefined, undefined, ctrl.signal))
      .then((r) => { if (!ctrl.signal.aborted) setRef(r); })
      .catch(() => undefined);

    const pollLatest = (): void => {
      getReferenceLatest(ctrl.signal)
        .then((reading) => {
          if (ctrl.signal.aborted) return;
          setLiveReading(reading);
          if (reading.frequency_hz !== null && reading.frequency_hz !== undefined) {
            const now = Date.now();
            if (liveStartRef.current === null) liveStartRef.current = now;
            const t_s = (now - liveStartRef.current) / 1000;
            const freq_hz = reading.frequency_hz;
            setLiveHistory((prev) => {
              const last = prev[prev.length - 1];
              if (last && Math.abs(t_s - last.t_s) < 0.4) return prev;
              const next = [...prev, { t_s, freq_hz }];
              return next.length > 120 ? next.slice(next.length - 120) : next;
            });
          }
        })
        .catch(() => undefined);
    };

    pollLatest();
    const id = window.setInterval(pollLatest, 2000);
    return () => {
      ctrl.abort();
      window.clearInterval(id);
    };
  }, []);

  const lastFreq =
    liveReading?.frequency_hz ??
    ref?.trace.freq_hz.filter((f): f is number => f !== null).at(-1) ??
    null;
  const refOk = ref?.health.passed === true || liveReading?.frequency_hz !== null && liveReading?.frequency_hz !== undefined;

  const openCase = (id: string, route: "/matching" | "/reports"): void => {
    setAnalysisId(id);
    router.push(`${route}?a=${id}`);
  };

  return (
    <div className="space-y-6">
      {/* Welcome band: what this is, and the one obvious first action. */}
      <section className="space-y-4 border-b border-border pb-6">
        <h1 className="max-w-3xl text-2xl font-semibold leading-snug text-text">{t("home.welcome")}</h1>
        <div className="flex flex-wrap gap-2">
          <Link
            href="/examine"
            className="inline-flex min-h-[44px] items-center rounded bg-accent px-4 text-sm font-semibold text-bg hover:bg-accent-hover focus-ring"
          >
            {t("home.cta.examine")}
          </Link>
          <Link
            href="/examine?scenarios=1"
            className="inline-flex min-h-[44px] items-center rounded border border-input px-4 text-sm font-semibold text-text hover:bg-panel-2 focus-ring"
          >
            {t("home.cta.scenario")}
          </Link>
        </div>
      </section>

      <section aria-labelledby="home-how">
        <h2 id="home-how" className="text-base font-semibold text-text">{t("home.how.title")}</h2>
        <ol className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-4">
          {HOW_STEPS.map((key, i) => (
            <li key={key} className="flex gap-2.5 rounded border border-border bg-panel p-3">
              <span aria-hidden className="font-mono text-sm font-semibold text-accent">{i + 1}</span>
              <span className="text-sm leading-snug text-text">{t(key)}</span>
            </li>
          ))}
        </ol>
      </section>

      <Card title={t("home.ready.title")} accent={refOk ? undefined : "warn"}>
        <ul className="text-sm">
          <li className="flex flex-wrap items-center justify-between gap-2 border-b border-border py-2">
            <span className="flex items-center gap-2 text-muted">
              {refOk ? <CheckIcon /> : <AlertIcon />}
              {t("home.ready.reference")}
            </span>
            <span className="flex flex-wrap items-center gap-2">
              {ref && <DataKindBadge kind={ref.data_kind} />}
              <span className={refOk ? "font-semibold text-ok" : "font-semibold text-warn"}>
                {refOk ? t("home.ready.ok") : t("home.ready.check")}
              </span>
              {ref && <span className="font-mono tabular-nums">{fmtHz(lastFreq, 4)}</span>}
            </span>
          </li>
          <li className="flex items-center justify-between gap-2 pt-2">
            <span className="flex items-center gap-2 text-muted">
              <CheckIcon />
              {t("home.ready.mode")}
            </span>
            <span className="font-medium text-text">{t("home.ready.modeValue")}</span>
          </li>
        </ul>

        {!refOk && (
          <p className="mt-3 text-sm">
            <span className="text-warn">{t("home.ready.noReference")}</span>{" "}
            <Link href="/live" className="font-semibold text-accent underline underline-offset-2 focus-ring">
              {t("home.ready.openLive")}
            </Link>
          </p>
        )}
      </Card>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Card title={t("home.case.title")}>
          {final ? (
            <div className="space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                <StatusBadge status={final.status} />
                <DataKindBadge kind={final.data_provenance.audio} />
              </div>
              <p className="text-sm leading-relaxed text-text">
                {t(`home.case.summary.${final.status}` as TKey)}
              </p>
              <span className="block truncate font-mono text-xs text-muted">{final.analysis_id}</span>
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => openCase(final.analysis_id, "/matching")}
                  className="min-h-[40px] rounded bg-accent px-4 text-sm font-semibold text-bg hover:bg-accent-hover focus-ring"
                >
                  {t("home.case.openMatching")}
                </button>
                <button
                  type="button"
                  onClick={() => openCase(final.analysis_id, "/reports")}
                  className="min-h-[40px] rounded border border-input px-4 text-sm font-semibold text-text hover:bg-panel-2 focus-ring"
                >
                  {t("home.case.openReports")}
                </button>
              </div>
            </div>
          ) : (
            <div className="space-y-2 text-sm text-muted">
              <p>{t("home.case.none")}</p>
              <p>{t("home.case.noneAction")}</p>
              <Link href="/examine" className="inline-flex min-h-[40px] items-center rounded border border-input px-4 font-semibold text-text hover:bg-panel-2 focus-ring">
                {t("home.cta.examine")}
              </Link>
            </div>
          )}
        </Card>

        <Card title={t("case.recent")}>
          {recentLoading && rows.length === 0 ? (
            <p className="text-sm text-muted">{t("common.loading")}</p>
          ) : rows.length === 0 ? (
            <div className="space-y-2 text-sm text-muted">
              <p>{t("home.recent.empty")}</p>
              <Link href="/examine" className="inline-flex min-h-[40px] items-center rounded border border-input px-4 font-semibold text-text hover:bg-panel-2 focus-ring">
                {t("home.cta.examine")}
              </Link>
            </div>
          ) : (
            <>
              {/* Phone stacked cards */}
              <ul className="space-y-2 sm:hidden">
                {rows.map((row) => (
                  <li key={row.id} className="relative rounded-lg border border-border bg-panel p-3 hover:bg-panel-2">
                    <div className="flex items-start justify-between gap-2">
                      <Link
                        href={`/matching?a=${row.id}`}
                        onClick={() => setAnalysisId(row.id)}
                        className="min-w-0 truncate font-medium text-text underline-offset-2 hover:underline focus-ring after:absolute after:inset-0"
                      >
                        {row.filename ?? row.final?.evidence_id ?? row.id}
                      </Link>
                      {row.final ? <StatusBadge status={row.final.status} /> : <span className="text-xs text-muted">—</span>}
                    </div>
                    <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
                      <span className="font-mono">{formatKathmandu(row.final?.created_utc)}</span>
                      {row.final && <DataKindBadge kind={row.final.data_provenance.audio} />}
                    </div>
                    <div className="mt-1 truncate font-mono text-xs text-muted">{row.id}</div>
                  </li>
                ))}
              </ul>

              {/* Tablet / desktop table */}
              <div className="hidden overflow-x-auto sm:block">
                <table className="w-full text-sm">
                <thead>
                  <tr className="text-left text-xs uppercase tracking-wide text-muted">
                    <th className="py-2 pr-3 font-medium">{t("home.recent.when")}</th>
                    <th className="py-2 pr-3 font-medium">{t("home.recent.recording")}</th>
                    <th className="py-2 pr-3 font-medium">{t("home.recent.verdict")}</th>
                    <th className="py-2 font-medium">{t("home.recent.dataKind")}</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((row) => (
                    <tr key={row.id} className="relative border-t border-border hover:bg-panel-2">
                      <td className="py-2 pr-3 font-mono text-xs text-muted">{formatKathmandu(row.final?.created_utc)}</td>
                      <td className="py-2 pr-3">
                        <Link
                          href={`/matching?a=${row.id}`}
                          onClick={() => setAnalysisId(row.id)}
                          className="font-medium text-text underline-offset-2 hover:underline focus-ring after:absolute after:inset-0"
                        >
                          {row.filename ?? row.final?.evidence_id ?? row.id}
                        </Link>
                        <span className="mt-0.5 block truncate font-mono text-xs text-muted">{row.id}</span>
                      </td>
                      <td className="py-2 pr-3">
                        {row.final ? <StatusBadge status={row.final.status} /> : <span className="text-muted">—</span>}
                      </td>
                      <td className="py-2">
                        {row.final ? <DataKindBadge kind={row.final.data_provenance.audio} /> : <span className="text-muted">—</span>}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </div>
            </>
          )}
        </Card>
      </div>

      <Card
        title={t("home.reference.title")}
        right={
          ref ? (
            <DataKindBadge kind={ref.data_kind} />
          ) : liveReading ? (
            <DataKindBadge kind={liveReading.data_kind} />
          ) : undefined
        }
      >
        {!ref && liveHistory.length === 0 ? <ChartSkeleton /> : !ref ? (
          <PlotlyChart
            testId="overview-reference"
            height={200}
            data={[{
              type: "scatter", mode: "lines+markers", name: "live f₀ (Hz)",
              x: liveHistory.map((p) => p.t_s), y: liveHistory.map((p) => p.freq_hz),
              line: { color: VIZ.cyan, width: 1.8 },
              marker: { size: 4, color: VIZ.cyan },
              hovertemplate: "t=%{x:.1f} s<br>f=%{y:.4f} Hz<extra></extra>",
            }]}
            layout={{ yaxis: { title: "Hz" }, xaxis: { title: "Elapsed (s)" } }}
          />
        ) : (
          <PlotlyChart
            testId="overview-reference"
            height={200}
            data={[{
              type: "scatter", mode: "lines", name: "f₀ (Hz)",
              x: ref.trace.t_s, y: ref.trace.freq_hz, connectgaps: false,
              line: { color: VIZ.cyan, width: 1.5 },
            }]}
            layout={{ yaxis: { title: "Hz", range: [49.9, 50.1] }, xaxis: { title: "s" } }}
          />
        )}
        <div className="mt-2 text-right">
          <Link href="/live" className="text-sm font-semibold text-accent underline underline-offset-2 focus-ring">
            {t("home.reference.openLive")}
          </Link>
        </div>
      </Card>

      <Card title={t("home.canCannot.title")}>
        <div className="grid grid-cols-1 gap-5 sm:grid-cols-2">
          <section>
            <h3 className="text-sm font-semibold text-ok">{t("home.can.title")}</h3>
            <ul className="mt-2 space-y-1.5 text-sm text-text">
              {CAN.map((key) => (
                <li key={key} className="flex gap-2">
                  <CheckIcon />
                  <span>{t(key)}</span>
                </li>
              ))}
            </ul>
          </section>
          <section>
            <h3 className="text-sm font-semibold text-text">{t("home.cannot.title")}</h3>
            <ul className="mt-2 space-y-1.5 text-sm text-muted">
              {CANNOT.map((key) => (
                <li key={key} className="flex gap-2">
                  <MinusIcon />
                  <span>{t(key)}</span>
                </li>
              ))}
            </ul>
          </section>
        </div>
      </Card>
    </div>
  );
}
