"use client";
import { useEffect, useState } from "react";
import "./print.css";
import { getReferenceTrace, reportDownloadUrl, tryGet } from "@/lib/api";
import type { ReferenceResult } from "@/lib/schemas";
import { useAnalysis } from "@/lib/useAnalysis";
import { DataKindBadge } from "@/components/DataKindBadge";
import { EmptyState } from "@/components/EmptyState";
import { ErrorState } from "@/components/ErrorState";
import { PlaceholderBanner } from "@/components/PlaceholderBanner";
import { SkeletonCard } from "@/components/Skeleton";
import { ReportView } from "@/components/reports/ReportView";
import { EvidenceManifest } from "@/components/reports/EvidenceManifest";
import { BackendReport } from "@/components/reports/BackendReport";
import { LanguageToggleReport } from "@/components/reports/LanguageToggleReport";
import { useReportT } from "@/lib/i18n_science";
import { useT } from "@/lib/i18n";

export default function ReportsPage(): JSX.Element {
  const { final, quality, extraction, match, edits, loading, error, refetch } = useAnalysis();
  const { t } = useReportT();
  const { t: tUi, lang } = useT();
  const [tab, setTab] = useState<"client" | "backend">("client");
  const [reference, setReference] = useState<ReferenceResult | null>(null);

  const sessionId = match?.reference_session_id ?? null;

  useEffect(() => {
    const ctrl = new AbortController();
    tryGet(() => getReferenceTrace(sessionId ?? "latest", undefined, undefined, ctrl.signal))
      .then((r) => { if (!ctrl.signal.aborted) setReference(r); })
      .catch(() => undefined);
    return () => ctrl.abort();
  }, [sessionId]);

  if (error) return <ErrorState message={error} onRetry={refetch} />;

  if (loading && !final) {
    return (
      <div className="space-y-4" aria-busy="true" aria-label="Loading report">
        <SkeletonCard />
        <SkeletonCard />
      </div>
    );
  }

  if (!final) {
    return <EmptyState title={t("report.noFinal")}>{t("report.expertReview")}</EmptyState>;
  }

  return (
    <div className="space-y-4">
      <div className="no-print flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-text">{t("report.title")}</h1>
          <p className="text-sm text-muted">{t("report.subtitle")}</p>
        </div>
        <DataKindBadge kind={final.data_provenance.audio} />
      </div>

      <div className="no-print">
        <PlaceholderBanner kind={final.data_provenance.audio} />
      </div>

      {/* Actions stay reachable while the report scrolls; hidden in print. */}
      <div className="no-print sticky top-0 z-20 flex flex-wrap items-center gap-2 rounded border border-border bg-panel px-3 py-2 shadow-sm">
        <LanguageToggleReport />
        <span aria-hidden className="mx-1 hidden h-5 w-px bg-border sm:block" />
        <a
          className="min-h-[40px] rounded border border-input px-3 text-sm leading-[40px] hover:border-accent focus-ring"
          href={reportDownloadUrl(final.analysis_id, lang, "md")}
          download
        >
          {tUi("reports.download.md")}
        </a>
        <a
          className="min-h-[40px] rounded border border-input px-3 text-sm leading-[40px] hover:border-accent focus-ring"
          href={reportDownloadUrl(final.analysis_id, lang, "json")}
          download
        >
          {tUi("reports.download.json")}
        </a>
        <button
          type="button"
          onClick={() => window.print()}
          className="min-h-[40px] rounded bg-accent px-3 text-sm font-semibold text-bg focus-ring"
        >
          {tUi("reports.print")}
        </button>
      </div>

      <div className="no-print flex gap-1 border-b border-border">
        {(["client", "backend"] as const).map((name) => (
          <button
            key={name}
            type="button"
            onClick={() => setTab(name)}
            className={tab === name
              ? "border-b-2 border-accent px-3 py-2 text-sm font-semibold text-accent"
              : "px-3 py-2 text-sm text-muted hover:text-text"}
          >
            {name === "client" ? tUi("reports.tab.client") : tUi("reports.tab.backend")}
          </button>
        ))}
      </div>

      {tab === "client" ? (
        <>
          <ReportView
            final={final}
            quality={quality}
            extraction={extraction}
            match={match}
            edits={edits}
            reference={reference}
            showLangToggle={false}
          />

          <EvidenceManifest
            final={final}
            quality={quality}
            extraction={extraction}
            match={match}
            edits={edits}
            reference={reference}
          />
        </>
      ) : (
        <BackendReport analysisId={final.analysis_id} />
      )}
    </div>
  );
}
