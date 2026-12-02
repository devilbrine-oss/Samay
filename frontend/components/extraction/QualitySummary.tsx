"use client";
import type { DataKind, QualityResult } from "@/lib/schemas";
import { Card } from "@/components/Card";
import { DataKindBadge } from "@/components/DataKindBadge";
import { useT } from "@/lib/i18n";

const STYLE: Record<QualityResult["quality_class"], string> = {
  usable: "border border-ok bg-ok-soft text-ok",
  weak: "border border-warn bg-warn-soft text-warn",
  unusable: "border border-bad bg-bad-soft text-bad",
};

/** The front-door answer: class, one sentence, and what decided it. */
export function QualitySummary({
  quality, kind, metadata,
}: {
  quality: QualityResult;
  kind: DataKind;
  metadata?: React.ReactNode;
}): JSX.Element {
  const { t } = useT();
  const label = {
    usable: t("extract.quality.usableLabel"),
    weak: t("extract.quality.weakLabel"),
    unusable: t("extract.quality.unusableLabel"),
  }[quality.quality_class];
  const sentence = {
    usable: t("extract.quality.usable"),
    weak: t("extract.quality.weak"),
    unusable: t("extract.quality.unusable"),
  }[quality.quality_class];

  return (
    <Card accent={quality.quality_class === "usable" ? "ok" : quality.quality_class === "weak" ? "warn" : "bad"} right={<DataKindBadge kind={kind} />}>
      <div className="flex flex-wrap items-center gap-3">
        <span
          data-testid="quality-class-badge"
          className={`inline-flex items-center rounded-full px-4 py-2 text-base font-semibold ${STYLE[quality.quality_class]}`}
        >
          {label}
        </span>
        <p className="min-w-0 flex-1 text-base leading-relaxed text-text" data-testid="quality-sentence">
          {sentence}
        </p>
      </div>

      {metadata}

      {quality.reasons.length > 0 && (
        <div className="mt-3 border-t border-border pt-3">
          <div className="text-xs uppercase tracking-[0.14em] text-muted">{t("extract.quality.reasons")}</div>
          <ul className="mt-1 list-disc space-y-1 pl-5 text-sm leading-snug text-muted">
            {quality.reasons.map((r, i) => <li key={i}>{r}</li>)}
          </ul>
        </div>
      )}
    </Card>
  );
}
