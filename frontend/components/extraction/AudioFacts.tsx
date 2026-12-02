"use client";
import { useState } from "react";
import type { AudioInfo } from "@/lib/schemas";
import { useT } from "@/lib/i18n";
import { fmtDuration, fmtHz } from "@/lib/format";

/** One row of facts, with the digest folded away behind Technical detail. */
export function AudioFacts({ audio }: { audio: AudioInfo }): JSX.Element {
  const { t } = useT();
  const [copied, setCopied] = useState(false);

  const copy = async (): Promise<void> => {
    if (!audio.source_sha256) return;
    try {
      await navigator.clipboard.writeText(audio.source_sha256);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };

  const facts = [
    { label: t("extract.audio.duration"), value: fmtDuration(audio.duration_s) },
    { label: t("extract.audio.sampleRate"), value: fmtHz(audio.sample_rate_hz, 0) },
    { label: t("extract.audio.codec"), value: audio.codec },
    { label: t("extract.audio.channel"), value: `${audio.channel_used} / ${audio.n_channels_original}` },
  ];

  return (
    <section className="rounded border border-border panel-surface px-3 py-2">
      <dl className="flex flex-wrap items-center gap-x-6 gap-y-1 text-sm" data-testid="audio-facts">
        {facts.map((f) => (
          <div key={f.label} className="flex items-baseline gap-2">
            <dt className="text-xs text-muted">{f.label}</dt>
            <dd className="font-mono tabular-nums text-text">{f.value}</dd>
          </div>
        ))}
      </dl>

      {audio.source_sha256 && (
        <details className="mt-1">
          <summary className="min-h-[40px] cursor-pointer select-none py-2 text-xs text-muted focus-ring">
            {t("extract.audio.technical")}
          </summary>
          <div className="flex flex-wrap items-start gap-2 pb-1">
            <code className="min-w-0 break-all font-mono text-xs text-muted">{audio.source_sha256}</code>
            <button
              type="button"
              onClick={() => void copy()}
              className="min-h-[40px] shrink-0 rounded border border-input px-3 text-xs font-medium text-text hover:border-accent focus-ring"
            >
              {copied ? t("extract.audio.copied") : t("extract.audio.copy")}
            </button>
          </div>
        </details>
      )}
    </section>
  );
}
