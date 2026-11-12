"use client";
import { useAnalysis } from "@/lib/useAnalysis";
import { Card } from "@/components/Card";
import { DataKindBadge } from "@/components/DataKindBadge";
import { EmptyState } from "@/components/EmptyState";
import { ErrorState } from "@/components/ErrorState";
import { PlaceholderBanner } from "@/components/PlaceholderBanner";
import { SkeletonCard } from "@/components/Skeleton";
import { HarmonicTraces } from "@/components/extraction/HarmonicTraces";
import { WindowQualityStrip } from "@/components/extraction/WindowQualityStrip";
import { QualityTable } from "@/components/extraction/QualityTable";
import { fmtBytes, fmtDuration, fmtHz } from "@/lib/format";

export default function ExtractionPage(): JSX.Element {
  const { extraction, loading, error, refetch } = useAnalysis();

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

  if (!extraction) {
    return (
      <EmptyState title="No extraction yet">
        Run an audio examination to populate harmonic traces and quality metrics.
      </EmptyState>
    );
  }

  const stripTrace = extraction.fused ?? Object.values(extraction.harmonic_traces)[0] ?? null;
  const audio = extraction.audio;

  return (
    <div className="space-y-4">
      <PlaceholderBanner kind={audio.data_kind} />

      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">ENF Extraction</h1>
          <p className="text-sm text-muted">
            Fundamental-equivalent frequency from each harmonic, fused for matching.
          </p>
        </div>
        <DataKindBadge kind={audio.data_kind} />
      </div>

      <Card title="Audio" right={<DataKindBadge kind={audio.data_kind} />}>
        <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
          <div>
            <dt className="text-[11px] uppercase tracking-wide text-muted">Duration</dt>
            <dd className="font-mono tabular-nums">{fmtDuration(audio.duration_s)}</dd>
          </div>
          <div>
            <dt className="text-[11px] uppercase tracking-wide text-muted">Sample rate</dt>
            <dd className="font-mono tabular-nums">{fmtHz(audio.sample_rate_hz, 0)}</dd>
          </div>
          <div>
            <dt className="text-[11px] uppercase tracking-wide text-muted">Codec</dt>
            <dd className="font-mono">{audio.codec}</dd>
          </div>
          <div>
            <dt className="text-[11px] uppercase tracking-wide text-muted">Channels used</dt>
            <dd className="font-mono">{audio.channel_used} / {audio.n_channels_original}</dd>
          </div>
        </dl>
        {audio.source_sha256 && (
          <div className="mt-3 truncate font-mono text-[11px] text-muted" title={audio.source_sha256}>
            SHA-256 · {audio.source_sha256}
          </div>
        )}
        <div className="mt-1 text-[11px] text-muted">
          Container payload ≈ {fmtBytes(audio.duration_s * audio.sample_rate_hz * 2)} (PCM estimate)
        </div>
      </Card>

      <HarmonicTraces extraction={extraction} />
      {stripTrace && <WindowQualityStrip trace={stripTrace} />}
      <QualityTable quality={extraction.quality} extraction={extraction} />
    </div>
  );
}
