"use client";
import clsx from "clsx";
import type { JobStatus } from "@/lib/schemas";
import { useT, type TKey } from "@/lib/i18n";

const STAGES = ["quality_check", "extraction", "reference", "reference_search", "edit_review", "verdict"] as const;

export function JobProgress({ job }: { job: JobStatus | null }): JSX.Element {
  const { t } = useT();
  const progress = job ? Math.round(job.progress * 100) : 0;
  const activeIdx = job ? STAGES.indexOf(job.stage as (typeof STAGES)[number]) : -1;
  return (
    <div aria-live="polite" data-testid="job-progress" className="space-y-3">
      <div className="h-2 w-full overflow-hidden rounded bg-panel-2">
        <div className="h-full bg-accent transition-all" style={{ width: `${progress}%` }} />
      </div>
      <ol className="grid grid-cols-2 gap-1 text-xs sm:grid-cols-3">
        {STAGES.map((s, i) => {
          const done = job?.state === "completed" || i < activeIdx;
          const active = i === activeIdx && job?.state !== "completed";
          return (
            <li
              key={s}
              className={clsx(
                "rounded px-2 py-1",
                done ? "text-ok" : active ? "text-accent" : "text-muted",
              )}
            >
              {done ? "✓ " : active ? "› " : "· "}
              {t(`job.${s}` as TKey)}
            </li>
          );
        })}
      </ol>
      <div className="text-right font-mono text-xs text-muted tabular-nums">{progress}%</div>
    </div>
  );
}
