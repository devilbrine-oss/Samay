"use client";
// Examiner state timeline: the 12 pipeline states plus TECHNICAL_FAILURE when it
// happened. A stage that was never reached is shown as skipped, never as "done".
import clsx from "clsx";
import type { AnalysisRun, AnalysisStateName } from "@/lib/schemas";
import { useT } from "@/lib/i18n";

const ORDER: AnalysisStateName[] = [
  "RECEIVED", "HASHED", "INSPECTED", "QUALITY_CHECK", "EXTRACTED",
  "REFERENCE_SEARCH", "MATCH_EVALUATION", "EDIT_REVIEW", "REPORT_READY", "CLOSED",
];

type Phase = "completed" | "current" | "skipped" | "failed";

function phases(run: AnalysisRun | null): Map<AnalysisStateName, Phase> {
  const result = new Map<AnalysisStateName, Phase>();
  for (const state of ORDER) result.set(state, "skipped");
  if (!run) return result;
  const visited = run.transitions.map((t) => t.to_state);
  const last = visited.length ? visited[visited.length - 1] : run.state;
  for (const state of visited) result.set(state, "completed");
  result.set(last, run.state === "TECHNICAL_FAILURE" ? "failed" : "current");
  if (visited.includes("INSUFFICIENT_SIGNAL")) result.set("INSUFFICIENT_SIGNAL", "failed");
  if (visited.includes("REJECTED_FILE")) result.set("REJECTED_FILE", "failed");
  return result;
}

export function StateTimeline({ run }: { run: AnalysisRun | null }): JSX.Element {
  const { t } = useT();
  const state = phases(run);
  const extra: AnalysisStateName[] = [];
  if (run?.transitions.some((x) => x.to_state === "INSUFFICIENT_SIGNAL")) extra.push("INSUFFICIENT_SIGNAL");
  if (run?.transitions.some((x) => x.to_state === "REJECTED_FILE")) extra.push("REJECTED_FILE");
  if (run?.state === "TECHNICAL_FAILURE") extra.push("TECHNICAL_FAILURE");

  return (
    <section aria-label={t("run.timeline")} className="rounded-lg border border-border bg-panel/60 p-3">
      <h2 className="pb-2 text-[11px] font-semibold uppercase tracking-[0.18em] text-muted">
        {t("run.timeline")}
      </h2>
      <ol className="space-y-1">
        {[...ORDER, ...extra].map((name) => {
          const phase = state.get(name) ?? "skipped";
          return (
            <li
              key={name}
              className={clsx(
                "flex items-center justify-between rounded px-2 py-1 text-xs",
                phase === "completed" && "text-fg",
                phase === "current" && "bg-accent/10 font-semibold text-accent",
                phase === "failed" && "text-amber-400",
                phase === "skipped" && "text-muted/50",
              )}
            >
              <span className="font-mono">{name.replace(/_/g, " ").toLowerCase()}</span>
              <span aria-label={phase} className="text-[10px] uppercase tracking-wide">
                {phase === "completed" ? "✓" : phase === "current" ? t("run.current")
                  : phase === "failed" ? "!" : t("run.skipped")}
              </span>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
