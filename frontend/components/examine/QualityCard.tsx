"use client";
import clsx from "clsx";
import type { DataKind, QualityResult } from "@/lib/schemas";
import { useT, type TKey } from "@/lib/i18n";
import { Card } from "@/components/Card";
import { DataKindBadge } from "@/components/DataKindBadge";

const TONE = {
  usable: "border-ok bg-ok-soft text-ok",
  weak: "border-warn bg-warn-soft text-warn",
  unusable: "border-bad bg-bad-soft text-bad",
} as const;

export function QualityCard({ quality, kind }: {
  quality: QualityResult;
  kind: DataKind;
}): JSX.Element {
  const { t } = useT();

  return (
    <Card
      title={t("examine.quality.title")}
      right={<DataKindBadge kind={kind} />}
      accent={quality.quality_class === "usable" ? "ok" : quality.quality_class === "weak" ? "warn" : "bad"}
    >
      <div className="space-y-3">
        <div>
          <span className={clsx("inline-flex rounded border px-3 py-1 text-base font-semibold", TONE[quality.quality_class])}>
            {t(`quality.${quality.quality_class}` as TKey)}
          </span>
          <p className="mt-2 text-sm leading-relaxed text-muted">
            {t(`examine.quality.note.${quality.quality_class}` as TKey)}
          </p>
        </div>

        <ul className="space-y-1.5">
          {quality.harmonic_quality.map((h) => (
            <li key={h.harmonic} className="flex items-center gap-2 text-xs">
              <span className="w-16 shrink-0 font-mono text-muted">{h.harmonic * 50} Hz</span>
              <span className="h-2 flex-1 overflow-hidden rounded bg-panel-2">
                <span
                  className="block h-full bg-accent"
                  style={{ width: `${Math.max(0, Math.min(100, ((h.snr_db_median ?? 0) / 30) * 100))}%` }}
                />
              </span>
              <span className="w-16 shrink-0 text-right font-mono tabular-nums text-text">
                {(h.snr_db_median ?? 0).toFixed(1)} dB
              </span>
            </li>
          ))}
        </ul>

        {quality.reasons.length > 0 && (
          <ul className="list-disc space-y-1 pl-5 text-xs text-muted">
            {quality.reasons.map((r, i) => <li key={i}>{r}</li>)}
          </ul>
        )}
      </div>
    </Card>
  );
}
