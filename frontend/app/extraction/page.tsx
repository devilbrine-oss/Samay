"use client";
import { useAnalysis } from "@/lib/useAnalysis";
import { DataKindBadge } from "@/components/DataKindBadge";
import { EmptyState } from "@/components/EmptyState";
import { ErrorState } from "@/components/ErrorState";
import { PlaceholderBanner } from "@/components/PlaceholderBanner";
import { SkeletonCard } from "@/components/Skeleton";
import { AudioFacts } from "@/components/extraction/AudioFacts";
import { QualitySummary } from "@/components/extraction/QualitySummary";
import { HarmonicTraces } from "@/components/extraction/HarmonicTraces";
import { WindowQualityStrip } from "@/components/extraction/WindowQualityStrip";
import { QualityTable } from "@/components/extraction/QualityTable";
import { useT } from "@/lib/i18n";

export default function ExtractionPage(): JSX.Element {
  const { t } = useT();
  const { analysisId, extraction, quality: qualityResult, loading, error, refetch } = useAnalysis();

  if (error) return <ErrorState message={error} onRetry={refetch} />;

  if (loading && !extraction) {
    return (
      <div className="space-y-4" aria-busy="true" aria-label="Loading extraction">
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

  if (!extraction) {
    return (
      <EmptyState
        title={t("empty.noExtraction")}
        action={{ label: t("empty.goExamine"), href: "/examine" }}
      >
        {t("empty.noExtraction.body")}
      </EmptyState>
    );
  }

  const stripTrace = extraction.fused ?? Object.values(extraction.harmonic_traces)[0] ?? null;
  const audio = extraction.audio;
  const quality = qualityResult ?? extraction.quality;

  return (
    <div className="space-y-4">
      <PlaceholderBanner kind={audio.data_kind} />

      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-text">{t("extract.title")}</h1>
          <p className="text-sm text-muted">{t("extract.subtitle")}</p>
        </div>
        <DataKindBadge kind={audio.data_kind} />
      </div>

      <AudioFacts audio={audio} />

      <QualitySummary quality={quality} kind={audio.data_kind} />

      <HarmonicTraces extraction={extraction} />
      {stripTrace && <WindowQualityStrip trace={stripTrace} />}
      <QualityTable quality={quality} extraction={extraction} />
    </div>
  );
}
