"use client";
import { useEffect, useRef, useState } from "react";
import type { PlotDatum, PlotLayout } from "react-plotly.js/factory";
import { API_BASE, USE_MOCKS } from "@/lib/api";
import { DataKindBadge } from "@/components/DataKindBadge";
import { StatusBadge } from "@/components/StatusBadge";
import { PlotlyChart } from "@/components/PlotlyChart";
import { LanguageToggleReport } from "@/components/reports/LanguageToggleReport";
import type { ReportArtifacts } from "@/components/reports/EvidenceManifest";
import { reportTemplates, useReportT } from "@/lib/i18n_science";
import { fmtNullable, fmtP, formatKathmandu, formatUtc } from "@/lib/format";
import { sparklinePath, VIZ } from "@/lib/viz";

type AgentText = { en: string; ne: string };

function parseAgent(body: unknown): AgentText | null {
  if (typeof body !== "object" || body === null) return null;
  const rec = body as Record<string, unknown>;
  const en = rec["en"] ?? rec["text_en"] ?? rec["summary_en"];
  const ne = rec["ne"] ?? rec["text_ne"] ?? rec["summary_ne"];
  if (typeof en === "string" && typeof ne === "string") return { en, ne };
  if (typeof en === "string") return { en, ne: en };
  return null;
}

/** Static figure: Plotly.toImage snapshot, falling back to an inline SVG. */
function ReportFigure({
  title, data, layout, fallback, testId,
}: {
  title: string;
  data: PlotDatum[];
  layout?: PlotLayout;
  fallback: readonly (number | null)[];
  testId: string;
}): JSX.Element {
  const [image, setImage] = useState<string | null>(null);
  const [ready, setReady] = useState(false);
  const graphRef = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!ready) return;
    let cancelled = false;
    const timer = setTimeout(() => {
      void (async () => {
        const gd = graphRef.current;
        if (!gd) return;
        try {
          const Plotly = (await import("plotly.js-cartesian-dist-min")).default;
          const uri = await Plotly.toImage(gd, { format: "svg", width: 660, height: 220 });
          if (!cancelled) setImage(uri);
        } catch {
          /* keep the inline SVG fallback */
        }
      })();
    }, 400);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [ready]);

  const path = sparklinePath(fallback, 640, 150);

  return (
    <figure className="report-section m-0" data-testid={testId}>
      <figcaption className="mb-1 text-[9px] uppercase tracking-[0.12em] text-muted">{title}</figcaption>
      {image ? (
        // eslint-disable-next-line @next/next/no-img-element
        <img src={image} alt={title} className="w-full rounded border border-border" />
      ) : (
        <svg
          viewBox="0 0 640 150"
          role="img"
          aria-label={title}
          data-testid={`${testId}-svg`}
          className="w-full rounded border border-border bg-panel-2/40"
        >
          <line x1="0" y1="149" x2="640" y2="149" stroke={VIZ.grid} strokeWidth="1" />
          <line x1="0" y1="75" x2="640" y2="75" stroke={VIZ.grid} strokeWidth="0.5" strokeDasharray="4 6" />
          {path && <path d={path} fill="none" stroke={VIZ.cyan} strokeWidth="1.6" />}
        </svg>
      )}
      <div className="report-figure-source" aria-hidden>
        <PlotlyChart
          data={data}
          layout={layout}
          height={220}
          testId={`${testId}-source`}
          onGraphDiv={(gd) => {
            graphRef.current = gd;
            if (gd) setReady(true);
          }}
        />
      </div>
    </figure>
  );
}

function ReportInterval({
  label, interval, uncertaintyMs, status,
}: {
  label: string;
  interval: readonly [string, string] | null;
  uncertaintyMs: number | null;
  status: "uncalibrated" | "calibrated";
}): JSX.Element {
  const from = interval?.[0] ?? null;
  const to = interval?.[1] ?? null;
  return (
    <div className="rounded border border-border p-2" data-testid="report-interval">
      <div className="text-[9px] uppercase tracking-[0.12em] text-muted">{label}</div>
      <div className="font-mono text-[10px] tabular-nums">
        {from ? formatUtc(from) : "—"} → {to ? formatUtc(to) : "—"}
      </div>
      <div className="font-mono text-[9px] tabular-nums text-muted">
        {from ? formatKathmandu(from) : "—"} → {to ? formatKathmandu(to) : "—"}
      </div>
      <div data-testid="report-uncertainty-line" className="text-[9px] font-semibold text-warn">
        ± {fmtNullable(uncertaintyMs, 0)} ms, {status}
      </div>
    </div>
  );
}

function Cell({ label, value }: { label: string; value: string }): JSX.Element {
  return (
    <div className="rounded border border-border px-2 py-1">
      <div className="text-[9px] uppercase tracking-[0.12em] text-muted">{label}</div>
      <div className="font-mono text-[11px] tabular-nums">{value}</div>
    </div>
  );
}

export function ReportView({
  final, quality, extraction, match, edits, reference,
}: ReportArtifacts): JSX.Element {
  const { t, lang } = useReportT();
  const [agent, setAgent] = useState<AgentText | null>(null);
  const [tab, setTab] = useState<"template" | "agent">("template");

  useEffect(() => {
    if (USE_MOCKS || typeof fetch !== "function") return;
    const ctrl = new AbortController();
    void (async () => {
      try {
        const res = await fetch(`${API_BASE}/api/reports/${final.analysis_id}`, {
          signal: ctrl.signal,
          headers: { Accept: "application/json" },
        });
        if (!res.ok) return;
        const body: unknown = await res.json();
        const parsed = parseAgent(body);
        if (parsed && !ctrl.signal.aborted) setAgent(parsed);
      } catch {
        /* Agent report is optional; the deterministic template always renders. */
      }
    })();
    return () => ctrl.abort();
  }, [final.analysis_id]);

  const synthetic = [final.data_provenance.audio, final.data_provenance.reference].some(
    (k) => k !== "measured" && k !== "live",
  );

  const bestLag = match?.candidates[0]?.lag_s ?? 0;
  const refTrace = reference?.trace ?? null;
  const fused = extraction?.fused ?? null;
  const curve = match?.correlation_curve ?? null;
  const series = edits?.series ?? null;
  const toDev = (f: number | null): number | null => (f === null ? null : (f - 50) * 1000);

  const overlayData: PlotDatum[] = [];
  if (refTrace) {
    overlayData.push({
      type: "scatter", mode: "lines", name: "reference",
      x: refTrace.t_s, y: refTrace.freq_hz.map(toDev),
      connectgaps: false, line: { color: VIZ.blue, width: 1.4 },
    });
  }
  if (fused) {
    overlayData.push({
      type: "scatter", mode: "lines", name: "audio",
      x: fused.t_s.map((x) => x - bestLag), y: fused.freq_hz.map(toDev),
      connectgaps: false, line: { color: VIZ.cyan, width: 1.8 },
    });
  }
  const overlayFallback = (refTrace?.freq_hz ?? fused?.freq_hz ?? []).map(toDev);
  const correlationData: PlotDatum[] = curve
    ? [{
        type: "scatter", mode: "lines", name: "rho",
        x: curve.lags_s, y: curve.rho, connectgaps: false,
        line: { color: VIZ.cyan, width: 1.4 },
      }]
    : [];
  const cusumData: PlotDatum[] = series
    ? [{
        type: "scatter", mode: "lines", name: "CUSUM+",
        x: series.t_s, y: series.cusum_pos, connectgaps: false,
        line: { color: VIZ.amber, width: 1.4 },
      }]
    : [];

  const limitations = Array.from(new Set([
    ...final.limitations,
    ...(match?.limitations ?? []),
    ...(edits?.limitations ?? []),
    ...(quality?.reasons ?? []),
    ...(reference?.health.warnings ?? []),
  ]));

  const sentences = reportTemplates[final.status][lang];
  const events = edits?.events ?? final.edit_events;
  const M = match?.null_replicates ?? 0;

  return (
    <div className="space-y-3">
      <div className="no-print flex flex-wrap items-center justify-between gap-3">
        <div role="tablist" aria-label={t("report.summary")} className="flex overflow-hidden rounded-lg border border-border text-xs">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "template"}
            onClick={() => setTab("template")}
            className={`px-3 py-1.5 font-semibold focus-ring ${tab === "template" ? "bg-accent text-bg" : "text-muted hover:text-text"}`}
          >
            {t("report.templateTab")}
          </button>
          {agent && (
            <button
              type="button"
              role="tab"
              data-testid="agent-tab"
              aria-selected={tab === "agent"}
              onClick={() => setTab("agent")}
              className={`px-3 py-1.5 font-semibold focus-ring ${tab === "agent" ? "bg-accent text-bg" : "text-muted hover:text-text"}`}
            >
              {t("report.agentTab")}
            </button>
          )}
        </div>
        <LanguageToggleReport />
      </div>

      <article className="report-sheet rise rounded-xl border border-border panel-surface p-5">
        {synthetic && (
          <div className="report-watermark" aria-hidden data-testid="report-watermark">
            {Array.from({ length: 12 }, (_, i) => <span key={i}>{t("report.watermark")}</span>)}
          </div>
        )}

        <div className="report-content space-y-3">
          <div className="report-section flex flex-wrap items-start justify-between gap-2 border-b border-border pb-2">
            <div>
              <h1 data-testid="report-title" className="text-lg font-bold tracking-tight">{t("report.title")}</h1>
              <p className="text-[10px] text-muted">{t("report.subtitle")}</p>
            </div>
            <div className="text-right text-[10px]">
              <div><span className="text-muted">{t("report.analysisId")}: </span><span className="font-mono">{final.analysis_id}</span></div>
              <div><span className="text-muted">{t("report.created")}: </span><span className="font-mono">{formatUtc(final.created_utc)}</span></div>
            </div>
          </div>

          <section className="report-section">
            <h2 className="mb-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-muted">{t("report.verdict")}</h2>
            <div className="flex flex-wrap items-center gap-3">
              <StatusBadge status={final.status} lang={lang} />
              {final.timestamp_assessment && final.timestamp_assessment !== final.status && (
                <span className="flex items-center gap-2">
                  <span className="text-[9px] uppercase tracking-[0.12em] text-muted">{t("report.timestampAssessment")}</span>
                  <StatusBadge status={final.timestamp_assessment} lang={lang} />
                </span>
              )}
            </div>
          </section>

          <section className="report-section">
            <h2 className="mb-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-muted">{t("report.keyNumbers")}</h2>
            <div className="grid grid-cols-2 gap-1.5 sm:grid-cols-5">
              <Cell label={t("report.correlation")} value={fmtNullable(final.correlation, 4)} />
              <Cell label={t("report.pValue")} value={final.empirical_p_value === null ? "—" : fmtP(final.empirical_p_value, M)} />
              <Cell label={t("report.uncertainty")} value={`± ${fmtNullable(final.timestamp_uncertainty_ms, 0)} ms`} />
              <Cell label={t("report.qualityClass")} value={final.quality_class ?? "—"} />
              <Cell label={t("report.usableHarmonics")} value={final.usable_harmonics_hz.length ? final.usable_harmonics_hz.join(", ") : "—"} />
            </div>
            <div className="report-grid-2 mt-1.5 grid grid-cols-1 gap-1.5 sm:grid-cols-2">
              <ReportInterval
                label={t("report.candidateInterval")}
                interval={final.candidate_interval_utc}
                uncertaintyMs={final.timestamp_uncertainty_ms}
                status={final.uncertainty_status}
              />
              <ReportInterval
                label={t("report.claimedInterval")}
                interval={final.claimed_interval_utc}
                uncertaintyMs={final.timestamp_uncertainty_ms}
                status={final.uncertainty_status}
              />
            </div>
          </section>

          <section className="report-section report-grid-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
            <div>
              <h2 className="mb-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-muted">{t("report.qualitySummary")}</h2>
              <table className="w-full text-[10px]">
                <tbody>
                  <tr><td className="text-muted">{t("report.enfDetected")}</td><td className="text-right font-mono">{final.enf_detected === null ? "—" : final.enf_detected ? t("report.yes") : t("report.no")}</td></tr>
                  <tr><td className="text-muted">{t("report.validFraction")}</td><td className="text-right font-mono">{quality ? `${(quality.valid_window_fraction * 100).toFixed(1)}%` : "—"}</td></tr>
                  <tr><td className="text-muted">{t("report.clipping")}</td><td className="text-right font-mono">{fmtNullable(quality?.clipping_ratio ?? null, 5)}</td></tr>
                </tbody>
              </table>
            </div>
            <div>
              <h2 className="mb-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-muted">{t("report.editSummary")}</h2>
              <table className="w-full text-[10px]">
                <tbody>
                  <tr><td className="text-muted">{t("report.eventCount")}</td><td className="text-right font-mono">{events.length}</td></tr>
                  <tr><td className="text-muted">{t("report.provisional")}</td><td className="text-right font-mono">{edits && !edits.detector_validated ? t("report.yes") : t("report.no")}</td></tr>
                  <tr>
                    <td className="text-muted">{t("report.referenceSession")}</td>
                    <td className="text-right font-mono">{match?.reference_session_id ?? reference?.session_id ?? "—"}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </section>

          <section className="report-section">
            <h2 className="mb-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-muted">{t("report.figures")}</h2>
            <div className="report-figures">
              <ReportFigure
                testId="figure-overlay"
                title={t("report.figureOverlay")}
                data={overlayData}
                fallback={overlayFallback}
                layout={{ yaxis: { title: "mHz" }, xaxis: { title: "s" }, showlegend: false }}
              />
              <ReportFigure
                testId="figure-correlation"
                title={t("report.figureCorrelation")}
                data={correlationData}
                fallback={curve?.rho ?? []}
                layout={{ yaxis: { title: "ρ" }, xaxis: { title: "lag (s)" }, showlegend: false }}
              />
              <ReportFigure
                testId="figure-cusum"
                title={t("report.figureCusum")}
                data={cusumData}
                fallback={series?.cusum_pos ?? []}
                layout={{ yaxis: { title: "CUSUM" }, xaxis: { title: "s" }, showlegend: false }}
              />
            </div>
          </section>

          <section className="report-section">
            <h2 className="mb-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-muted">
              {tab === "agent" ? t("report.agentTab") : t("report.summary")}
            </h2>
            {tab === "agent" && agent ? (
              <p className="whitespace-pre-wrap text-[10px] leading-relaxed">{agent[lang]}</p>
            ) : (
              <ol className="list-decimal space-y-0.5 pl-4 text-[10px] leading-relaxed" data-testid="report-summary">
                {sentences.map((s, i) => <li key={i}>{s}</li>)}
              </ol>
            )}
            <p className="mt-1 text-[10px] font-semibold text-warn">{t("report.expertReview")}</p>
          </section>

          <section className="report-section report-grid-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
            <div>
              <h2 className="mb-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-muted">{t("report.provenance")}</h2>
              <table className="w-full text-[10px]">
                <tbody>
                  <tr>
                    <td className="text-muted">{t("report.audio")}</td>
                    <td className="text-right"><DataKindBadge kind={final.data_provenance.audio} /></td>
                  </tr>
                  <tr>
                    <td className="text-muted">{t("report.reference")}</td>
                    <td className="text-right"><DataKindBadge kind={final.data_provenance.reference} /></td>
                  </tr>
                </tbody>
              </table>
              <div className="mt-1 text-[9px]">
                <div><span className="text-muted">{t("report.algorithm")}: </span><span className="font-mono">{final.algorithm_version}</span></div>
                <div className="truncate"><span className="text-muted">{t("report.configHash")}: </span><span className="font-mono" title={final.config_hash}>{final.config_hash || "—"}</span></div>
              </div>
            </div>
            <div>
              <h2 className="mb-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-muted">{t("report.healthSummary")}</h2>
              <table className="w-full text-[10px]">
                <tbody>
                  <tr><td className="text-muted">{t("report.passed")}</td><td className="text-right font-mono">{reference ? (reference.health.passed ? t("report.pass") : t("report.check")) : "—"}</td></tr>
                  <tr><td className="text-muted">{t("report.gaps")}</td><td className="text-right font-mono">{reference?.health.gaps.length ?? "—"}</td></tr>
                  <tr><td className="text-muted">{t("report.clockUncertainty")}</td><td className="text-right font-mono">{fmtNullable(reference?.health.clock_uncertainty_ms ?? null, 0)} ms</td></tr>
                  <tr><td className="text-muted">{t("report.fsEst")}</td><td className="text-right font-mono">{fmtNullable(reference?.health.fs_est_hz ?? null, 2)}</td></tr>
                </tbody>
              </table>
            </div>
          </section>

          <section className="report-section">
            <h2 className="mb-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-warn">{t("report.limitations")}</h2>
            <ul className="list-disc space-y-0.5 pl-4 text-[9px] leading-snug text-muted">
              {limitations.length === 0 ? <li>—</li> : limitations.map((l, i) => <li key={i}>{l}</li>)}
            </ul>
            <p className="mt-1 text-[8px] text-muted">{t("report.printNote")}</p>
          </section>
        </div>
      </article>
    </div>
  );
}
