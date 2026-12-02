"use client";
import { useEffect, useState } from "react";
import { useAnalysis } from "@/lib/useAnalysis";
import type { DataKind } from "@/lib/schemas";
import { Card } from "@/components/Card";
import { Collapse } from "@/components/Collapse";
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
import { fmtNullable, fmtP } from "@/lib/format";
import { useT } from "@/lib/i18n";

const SEARCH_NOT_RUN =
  "The reference search was not run for this analysis, so no correlation, candidates, or null " +
  "distribution are available. This is a valid outcome and is not evidence about the recording.";

export default function MatchingPage(): JSX.Element {
  const { t } = useT();
  const { analysisId, final, match, extraction, quality, loading, error, refetch } = useAnalysis();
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

  if (!analysisId) {
    return (
      <EmptyState
        title={t("empty.noCase")}
        action={{ label: t("empty.goExamine"), href: "/examine" }}
      >
        {t("empty.noCase.body")}
      </EmptyState>
    );
  }

  if (!match) {
    // A gate failure is a result, not a missing step: say so and point at the reason.
    const gateStopped = quality !== null && (quality.quality_class === "unusable" || quality.enf_detected === false);
    return (
      <EmptyState
        title={gateStopped ? t("empty.noMatchGate") : t("empty.noMatch")}
        action={{ label: t("empty.goExtraction"), href: "/extraction" }}
      >
        {gateStopped ? t("empty.noMatchGate.body") : t("empty.noMatch.body")}
      </EmptyState>
    );
  }

  const kind: DataKind = final?.data_provenance.audio ?? extraction?.audio.data_kind ?? "measured";
  const limitations = Array.from(new Set([...(final?.limitations ?? []), ...match.limitations]));

  const claimed = final?.claimed_interval_utc ?? match.claimed_interval_utc ?? null;
  const candidate = final?.candidate_interval_utc ?? match.candidate_interval_utc ?? null;
  const offsetS =
    claimed && candidate ? (Date.parse(candidate[0]) - Date.parse(claimed[0])) / 1000 : null;

  const p = match.empirical_p_value ?? final?.empirical_p_value ?? null;

  return (
    <div className="space-y-4">
      <PlaceholderBanner kind={final?.data_provenance.audio ?? kind} />

      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-text">{t("matching.title")}</h1>
          <p className="text-sm text-muted">{t("matching.subtitle")}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span
            className={`rounded-full border px-2.5 py-1 font-semibold ${
              match.searched ? "border-ok bg-ok-soft text-ok" : "border-info bg-info-soft text-info"
            }`}
          >
            {match.searched ? t("matching.search.performed") : t("matching.search.notRun")}
          </span>
          <span className="rounded-full border border-border px-2.5 py-1 font-mono text-muted">
            {match.n_lags_tested} {t("matching.lags")}
          </span>
          <span className="rounded-full border border-border px-2.5 py-1 font-mono text-muted">
            {t("matching.coverage")}{" "}
            {match.reference_coverage_fraction === null
              ? "—"
              : `${(match.reference_coverage_fraction * 100).toFixed(1)}%`}
          </span>
          <DataKindBadge kind={kind} />
        </div>
      </div>

      <VerdictCard final={final} match={match} kind={kind} />

      {!match.searched && (
        <Card accent="info" className="bg-info-soft" right={<DataKindBadge kind={kind} />}>
          <p className="text-sm leading-relaxed text-info">{SEARCH_NOT_RUN}</p>
        </Card>
      )}

      <OverlayPlot match={match} extraction={extraction} selectedLagS={selectedLagS} />

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <CandidateTable match={match} kind={kind} selectedLagS={selectedLagS} onSelect={setSelectedLagS} />
        <UncertaintyBreakdown
          components={match.uncertainty_components_ms}
          totalMs={match.timestamp_uncertainty_ms}
          status={match.uncertainty_status}
          kind={kind}
        />
      </div>

      <Collapse
        title={t("matching.section.correlation")}
        value={`ρ ${fmtNullable(match.best_correlation, 4)}`}
      >
        <CorrelationPlot match={match} kind={kind} selectedLagS={selectedLagS} />
      </Collapse>

      <Collapse
        title={t("matching.section.null")}
        value={`p ${p === null ? "—" : fmtP(p, match.null_replicates)}`}
      >
        <NullHistogram match={match} kind={kind} />
      </Collapse>

      <Collapse title={t("matching.section.context")} value={`${match.n_lags_tested} ${t("matching.lags")}`}>
        <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
          <div>
            <dt className="text-xs uppercase tracking-[0.12em] text-muted">Reference session</dt>
            <dd className="truncate font-mono text-xs">{match.reference_session_id ?? "—"}</dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-[0.12em] text-muted">Best ρ</dt>
            <dd className="font-mono tabular-nums">{fmtNullable(match.best_correlation, 4)}</dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-[0.12em] text-muted">Secondary ρ</dt>
            <dd className="font-mono tabular-nums">{fmtNullable(match.secondary_correlation, 4)}</dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-[0.12em] text-muted">Runtime</dt>
            <dd className="font-mono tabular-nums">{fmtNullable(match.runtime_s, 2)} s</dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-[0.12em] text-muted">{t("matching.offset")}</dt>
            <dd className="font-mono tabular-nums">
              {offsetS === null ? "—" : `${offsetS >= 0 ? "+" : ""}${offsetS.toFixed(1)} s`}
            </dd>
          </div>
          <div>
            <dt className="text-xs uppercase tracking-[0.12em] text-muted">{t("matching.nullMethod")}</dt>
            <dd className="truncate font-mono text-xs">{match.null_method ?? "—"}</dd>
          </div>
        </dl>
      </Collapse>

      <LimitationsPanel items={limitations} />
    </div>
  );
}
