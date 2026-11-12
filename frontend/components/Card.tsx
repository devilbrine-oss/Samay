import clsx from "clsx";
import type { ReactNode } from "react";

type Accent = "accent" | "ok" | "warn" | "bad" | "info";

const RAIL: Record<Accent, string> = {
  accent: "bg-accent", ok: "bg-ok", warn: "bg-warn", bad: "bg-bad", info: "bg-info",
};

export function Card({ title, children, className, right, accent }: {
  title?: string;
  children: ReactNode;
  className?: string;
  right?: ReactNode;
  accent?: Accent;
}): JSX.Element {
  return (
    <section
      className={clsx(
        "rise relative overflow-hidden rounded-xl border border-border panel-surface p-4",
        "transition-colors duration-200 hover:border-[#2c4066]",
        className,
      )}
    >
      {accent && (
        <span aria-hidden className={clsx("absolute inset-x-0 top-0 h-px opacity-70", RAIL[accent])} />
      )}
      {(title || right) && (
        <header className="mb-3 flex items-center justify-between gap-2">
          {title && (
            <h2 className="text-[11px] font-semibold uppercase tracking-[0.14em] text-muted">{title}</h2>
          )}
          {right}
        </header>
      )}
      {children}
    </section>
  );
}
