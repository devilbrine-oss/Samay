"use client";
import { useEffect, useMemo, useState } from "react";
import { useAnalysis } from "@/lib/useAnalysis";
import type { DataKind } from "@/lib/schemas";
import { DataKindBadge } from "@/components/DataKindBadge";
import { EmptyState } from "@/components/EmptyState";
import { ErrorState } from "@/components/ErrorState";
import { LimitationsPanel } from "@/components/LimitationsPanel";
import { PlaceholderBanner } from "@/components/PlaceholderBanner";
import { SkeletonCard } from "@/components/Skeleton";
import { EditTimeline } from "@/components/edits/EditTimeline";
import { CusumPlot } from "@/components/edits/CusumPlot";
import { EventTable } from "@/components/edits/EventTable";
import { useT } from "@/lib/i18n";

export default function EditsPage(): JSX.Element {
  const { analysisId, edits, extraction, final, quality, loading, error, refetch } = useAnalysis();
  const { t } = useT();
  const [selectedId, setSelectedId] = useState<string | null>(null);

  const firstId = edits?.events[0]?.event_id ?? null;
  useEffect(() => {
    setSelectedId((current) => {
      if (!edits) return null;
      if (current && edits.events.some((e) => e.event_id === current)) return current;
      return firstId;
    });
  }, [edits, firstId]);

  const durationS = useMemo(() => {
    const fromAudio = extraction?.audio.duration_s;
    if (typeof fromAudio === "number" && fromAudio > 0) return fromAudio;
    const series = edits?.series?.t_s ?? [];
    const lastSeries = series.length > 0 ? series[series.length - 1] : 0;
    const lastEvent = (edits?.events ?? []).reduce((m, e) => Math.max(m, e.time_end_s), 0);
    return Math.max(lastSeries, lastEvent, 1);
  }, [extraction?.audio.duration_s, edits]);

  if (error) return <ErrorState message={error} onRetry={refetch} />;

  if (loading && !edits) {
    return (
      <div className="space-y-4" aria-busy="true" aria-label="Loading edit review">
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

  if (!edits) {
    const gateStopped = quality !== null && (quality.quality_class === "unusable" || quality.enf_detected === false);
    return (
      <EmptyState
        title={gateStopped ? t("empty.noEditsGate") : t("empty.noEdits")}
        action={{ label: t("empty.goExtraction"), href: "/extraction" }}
      >
        {gateStopped ? t("empty.noEditsGate.body") : t("empty.noEdits.body")}
      </EmptyState>
    );
  }

  const kind: DataKind = extraction?.audio.data_kind ?? final?.data_provenance.audio ?? "measured";
  const selectedEvent = edits.events.find((e) => e.event_id === selectedId) ?? null;
  const limitations = Array.from(new Set([...(final?.limitations ?? []), ...edits.limitations]));

  return (
    <div className="space-y-4">
      <PlaceholderBanner kind={final?.data_provenance.audio ?? kind} />

      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-text">Edit Review</h1>
          <p className="text-sm text-muted">
            Candidate discontinuities for human review — thresholds and false-alarm behaviour are provisional.
          </p>
        </div>
        <div className="flex items-center gap-2 text-xs">
          <span className="rounded-full border border-border px-2.5 py-1 font-mono text-muted">
            {edits.events.length} event{edits.events.length === 1 ? "" : "s"}
          </span>
          <DataKindBadge kind={kind} />
        </div>
      </div>

      <EditTimeline
        edits={edits}
        durationS={durationS}
        selectedId={selectedId}
        onSelect={setSelectedId}
        kind={kind}
      />
      <CusumPlot edits={edits} selectedEvent={selectedEvent} kind={kind} />
      <EventTable edits={edits} kind={kind} selectedId={selectedId} onSelect={setSelectedId} />
      <LimitationsPanel items={limitations} />
    </div>
  );
}
