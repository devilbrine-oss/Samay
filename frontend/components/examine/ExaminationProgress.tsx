"use client";
import { useEffect, useState } from "react";
import clsx from "clsx";
import type { JobStatus } from "@/lib/schemas";
import { useT, type TKey } from "@/lib/i18n";
import { fmtDuration } from "@/lib/format";

const STAGES = ["quality_check", "extraction", "reference", "reference_search", "edit_review", "verdict"] as const;

function DoneIcon(): JSX.Element {
  return (
    <svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden className="shrink-0 text-ok">
      <path d="M3 8.5 6.3 12 13 4.5" />
    </svg>
  );
}

// One panel instead of a thin bar plus a thirteen-row state list. The technical
// timeline still exists, collapsed, in the page.
export function ExaminationProgress({ job, startedAt }: {
  job: JobStatus | null;
  startedAt: number | null;
}): JSX.Element {
  const { t } = useT();
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, []);

  const activeIdx = job?.stage ? STAGES.indexOf(job.stage as (typeof STAGES)[number]) : -1;
  const finished = job?.state === "completed" || job?.state === "inconclusive";
  const elapsed = startedAt ? Math.max(0, Math.floor((now - startedAt) / 1000)) : 0;

  return (
    <section aria-live="polite" className="rounded border border-border bg-panel">
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-4 py-3">
        <h2 className="text-base font-semibold text-text">{t("examine.progress.title")}</h2>
        <span className="font-mono text-xs tabular-nums text-muted">
          {t("examine.progress.elapsed")} {fmtDuration(elapsed)}
        </span>
      </header>
      <ol className="space-y-0.5 p-3">
        {STAGES.map((stage, i) => {
          const done = finished || i < activeIdx;
          const active = !done && i === activeIdx;
          return (
            <li key={stage} className={clsx("rounded px-2 py-1.5", active && "bg-accent-soft")}>
              <div className="flex items-center gap-2 text-sm">
                {done ? (
                  <DoneIcon />
                ) : (
                  <span aria-hidden className={clsx("grid h-3.5 w-3.5 shrink-0 place-items-center", active ? "text-accent" : "text-muted")}>
                    <span className={clsx("h-1.5 w-1.5 rounded-full", active ? "bg-accent" : "bg-border")} />
                  </span>
                )}
                <span className={clsx(done ? "text-text" : active ? "font-semibold text-accent" : "text-muted")}>
                  {t(`examine.stage.${stage}` as TKey)}
                </span>
              </div>
              {active && (
                <span aria-hidden className="mt-1.5 block h-0.5 w-24 animate-pulse rounded-full bg-accent" />
              )}
            </li>
          );
        })}
      </ol>
    </section>
  );
}
