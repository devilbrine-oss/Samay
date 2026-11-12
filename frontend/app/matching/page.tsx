"use client";
import { useEffect, useState } from "react";
import { useAnalysis } from "@/lib/useAnalysis";
import type { DataKind } from "@/lib/schemas";
import { Card } from "@/components/Card";
import { DataKindBadge } from "@/components/DataKindBadge";
import { EmptyState } from "@/components/EmptyState";
import { ErrorState } from "@/components/ErrorState";
import { LimitationsPanel } from "@/components/LimitationsPanel";
import { PlaceholderBanner } from "@/components/PlaceholderBanner";
import { SkeletonCard } from "@/components/Skeleton";
import { VerdictCard } from "@/components/matching/VerdictCard";
import { OverlayPlot } from "@/components/matching/OverlayPlot";
import { CorrelationPlot } from "@/components/matching/CorrelationPlot";
import { NullHistogram } from "@/components/matching/NullHistogram";
import { CandidateTable } from "@/components/matching/CandidateTable";
import { UncertaintyBreakdown } from "@/components/matching/UncertaintyBreakdown";
import { fmtNullable } from "@/lib/format";

export default function MatchingPage(): JSX.Element {
  const { final, match, extraction, loading, error, refetch } = useAnalysis();
  const [selectedLagS, setSelectedLagS] = useState<number | null>(null);

  const bestLag = match?.candidates[0]?.lag_s ?? null;
  useEffect(() => {
    setSelectedLagS(bestLag);
  }, [bestLag, match?.analysis_id]);

  if (error) return <ErrorState message={error} onRetry={refetch} />;

  if (loading && !match) {
    return (
      <div className="space-y-4" aria-busy="true" aria-label="Loading match">
        <SkeletonCard />
        <SkeletonCard />
        <SkeletonCard />
      </div>
    );
  }

  if (!match) {
    return (
      <EmptyState title="No match result yet">
        The reference search runs after extraction and the quality gate. Open an analysis that reached the
        reference-search stage.
      </EmptyState>
    );
  }

  const kind: DataKind = final?.data_provenance.audio ?? extraction?.audio.data_kind ?? "measured";
  const limitations = Array.from(new Set([...(final?.limitations ?? []), ...match.limitations]));

  return (
    <div className="space-y-4">
      <PlaceholderBanner kind={final?.data_provenance.audio ?? kind} />

      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">Matching Lab</h1>
          <p className="text-sm text-muted">
            Search maxima, alternative lags, and the uncertainty budget behind the timestamp estimate.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-[11px]">
          <span className={`rounded-full border px-2.5 py-1 font-semibold ${
            match.searched ? "border-ok/50 bg-ok/10 text-ok" : "border-warn/50 bg-warn/10 text-warn"
          }`}>
            {match.searched ? "SEARCH PERFORMED" : "SEARCH NOT RUN"}
          </span>
          <span className="rounded-full border border-border px-2.5 py-1 font-mono text-muted">
            {match.n_lags_tested} lags
          </span>
          <span className="rounded-full border border-border px-2.5 py-1 font-mono text-muted">
            coverage {match.reference_coverage_fraction === null
              ? "—"
              : `${(match.reference_coverage_fraction * 100).toFixed(1)}%`}
          </span>
          <DataKindBadge kind={kind} />
        </div>
      </div>

      <VerdictCard final={final} match={match} kind={kind} />

      {!match.searched && (
        <Card accent="warn" right={<DataKindBadge kind={kind} />}>
          <p className="text-sm text-warn">
            The reference search was not run for this analysis, so no correlation, candidates, or null
            distribution are available. This is a valid outcome and is not evidence about the recording.
          </p>
        </Card>
      )}

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <CandidateTable match={match} kind={kind} selectedLagS={selectedLagS} onSelect={setSelectedLagS} />
        <UncertaintyBreakdown
          components={match.uncertainty_components_ms}
          totalMs={match.timestamp_uncertainty_ms}
          status={match.uncertainty_status}
          kind={kind}
        />
      </div>

      <OverlayPlot match={match} extraction={extraction} selectedLagS={selectedLagS} />

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <CorrelationPlot match={match} kind={kind} selectedLagS={selectedLagS} />
        <NullHistogram match={match} kind={kind} />
      </div>

      <Card title="Search context" right={<DataKindBadge kind={kind} />}>
        <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
          <div>
            <dt className="text-[10px] uppercase tracking-[0.12em] text-muted">Reference session</dt>
            <dd className="truncate font-mono text-xs">{match.reference_session_id ?? "—"}</dd>
          </div>
          <div>
            <dt className="text-[10px] uppercase tracking-[0.12em] text-muted">Best ρ</dt>
            <dd className="font-mono tabular-nums">{fmtNullable(match.best_correlation, 4)}</dd>
          </div>
          <div>
            <dt className="text-[10px] uppercase tracking-[0.12em] text-muted">Secondary ρ</dt>
            <dd className="font-mono tabular-nums">{fmtNullable(match.secondary_correlation, 4)}</dd>
          </div>
          <div>
            <dt className="text-[10px] uppercase tracking-[0.12em] text-muted">Runtime</dt>
            <dd className="font-mono tabular-nums">{fmtNullable(match.runtime_s, 2)} s</dd>
          </div>
        </dl>
      </Card>

      <LimitationsPanel items={limitations} />
    </div>
  );
}
