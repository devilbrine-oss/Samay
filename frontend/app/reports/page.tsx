"use client";
import { useEffect, useState } from "react";
import "./print.css";
import { getReferenceTrace, tryGet } from "@/lib/api";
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
import { useReportT } from "@/lib/i18n_science";
import { useT } from "@/lib/i18n";

export default function ReportsPage(): JSX.Element {
  const { final, quality, extraction, match, edits, loading, error, refetch } = useAnalysis();
  const { t } = useReportT();
  const { t: tUi } = useT();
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
          <h1 className="text-xl font-semibold tracking-tight">{t("report.title")}</h1>
          <p className="text-sm text-muted">{t("report.subtitle")}</p>
        </div>
        <DataKindBadge kind={final.data_provenance.audio} />
      </div>

      <div className="no-print">
        <PlaceholderBanner kind={final.data_provenance.audio} />
      </div>

      <div className="no-print flex gap-1 border-b border-border">
        {(["client", "backend"] as const).map((name) => (
          <button
            key={name}
            type="button"
            onClick={() => setTab(name)}
            className={tab === name
              ? "border-b-2 border-accent px-3 py-1.5 text-sm font-semibold text-accent"
              : "px-3 py-1.5 text-sm text-muted hover:text-fg"}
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
