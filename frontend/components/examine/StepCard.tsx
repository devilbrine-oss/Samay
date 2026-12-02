"use client";
import clsx from "clsx";
import type { ReactNode } from "react";
import { useT } from "@/lib/i18n";

// One numbered step of the examination flow. A finished step shows a check and
// keeps its number readable for the sequence.
export function StepCard({ id, step, title, done, children }: {
  id: string;
  step: number;
  title: string;
  done?: boolean;
  children: ReactNode;
}): JSX.Element {
  const { t } = useT();
  return (
    <section id={id} className="scroll-mt-24 rounded border border-border bg-panel">
      <header className="flex items-center gap-2.5 border-b border-border px-4 py-3">
        <span
          aria-hidden
          className={clsx(
            "grid h-7 w-7 shrink-0 place-items-center rounded-full border font-mono text-sm font-semibold",
            done ? "border-ok bg-ok-soft text-ok" : "border-border bg-panel-2 text-muted",
          )}
        >
          {done ? "✓" : step}
        </span>
        <h2 className="text-base font-semibold text-text">{title}</h2>
        {done && <span className="ml-auto text-xs font-medium text-ok">{t("step.done")}</span>}
      </header>
      <div className="p-4">{children}</div>
    </section>
  );
}
