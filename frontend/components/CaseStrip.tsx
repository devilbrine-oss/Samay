"use client";
import Link from "next/link";
import clsx from "clsx";
import { useT, type TKey } from "@/lib/i18n";
import { StatusBadge } from "@/components/StatusBadge";
import { DataKindBadge } from "@/components/DataKindBadge";
import type {
  DataKind, EditResult, ExtractionResult, FinalResult, MatchResult, QualityResult,
} from "@/lib/schemas";

type StepState = "done" | "skipped" | "notRun";

const STATE_LABEL: Record<StepState, TKey> = {
  done: "case.step.done",
  skipped: "case.step.skipped",
  notRun: "case.step.notRun",
};

function StepGlyph({ state }: { state: StepState }): JSX.Element {
  if (state === "done") {
    return (
      <svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
        <path d="M3 8.5 6.3 12 13 4.5" />
      </svg>
    );
  }
  if (state === "skipped") {
    return (
      <svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden>
        <path d="M3 8h10" />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" aria-hidden>
      <circle cx="8" cy="8" r="5.2" />
    </svg>
  );
}

// Answers "where am I and what is left" on the four investigation pages.
// A step the quality gate never reached is shown as skipped, never as done.
export function CaseStrip({
  analysisId, final, quality, extraction, match, edits,
}: {
  analysisId: string | null;
  final: FinalResult | null;
  quality: QualityResult | null;
  extraction: ExtractionResult | null;
  match: MatchResult | null;
  edits: EditResult | null;
}): JSX.Element | null {
  const { t } = useT();

  if (!analysisId) return null;

  const gateStopped = Boolean(
    quality && (!quality.enf_detected || quality.quality_class === "unusable"),
  );
  const later = (present: boolean): StepState => (present ? "done" : gateStopped ? "skipped" : "notRun");

  const steps: Array<{ key: TKey; href: string; state: StepState }> = [
    { key: "case.step.recording", href: "/extraction", state: "done" },
    { key: "case.step.quality", href: "/extraction", state: quality ? "done" : "notRun" },
    { key: "case.step.match", href: "/matching", state: later(Boolean(match)) },
    { key: "case.step.edits", href: "/edits", state: later(Boolean(edits)) },
    { key: "case.step.report", href: "/reports", state: later(Boolean(final)) },
  ];

  const kind: DataKind | null =
    final?.data_provenance.audio ?? extraction?.audio.data_kind ?? null;

  return (
    <div className="sticky top-16 z-30 border-b border-border bg-panel">
      <div className="mx-auto flex max-w-[1280px] flex-wrap items-center gap-x-4 gap-y-2 px-4 py-2">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <span className="truncate text-sm font-medium text-text" title={analysisId}>
            {final?.evidence_id ?? analysisId}
          </span>
          {final && <StatusBadge status={final.status} />}
          {kind && <DataKindBadge kind={kind} />}
        </div>

        <nav aria-label={t("case.strip")} className="ml-auto overflow-x-auto">
          <ol className="flex items-center gap-1">
            {steps.map((step, i) => (
              <li key={step.key} className="flex items-center gap-1">
                {i > 0 && <span aria-hidden className="h-px w-3 bg-border" />}
                <Link
                  href={step.href}
                  className={clsx(
                    "flex min-h-[40px] items-center gap-1.5 rounded px-2 text-sm transition-colors focus-ring",
                    step.state === "done" ? "text-text hover:bg-panel-2" : "text-muted hover:bg-panel-2",
                  )}
                >
                  <StepGlyph state={step.state} />
                  <span>{t(step.key)}</span>
                  <span aria-hidden className="text-muted">·</span>
                  <span className="text-xs text-muted">{t(STATE_LABEL[step.state])}</span>
                </Link>
              </li>
            ))}
          </ol>
        </nav>
      </div>
    </div>
  );
}
