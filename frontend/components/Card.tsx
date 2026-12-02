import clsx from "clsx";
import type { ReactNode } from "react";

type Accent = "accent" | "ok" | "warn" | "bad" | "info";

// Only cards that carry a status meaning get the coloured edge; the rest stay
// plain paper so colour never becomes decoration.
const EDGE: Record<Accent, string> = {
  accent: "var(--accent)",
  ok: "var(--ok)",
  warn: "var(--warn)",
  bad: "var(--bad)",
  info: "var(--info)",
};

export function Card({ title, children, className, right, accent, bare }: {
  title?: string;
  children: ReactNode;
  className?: string;
  right?: ReactNode;
  accent?: Accent;
  /** No header: used when an outer section already names the content. */
  bare?: boolean;
}): JSX.Element {
  return (
    <section
      className={clsx(
        "relative rounded border border-border panel-surface p-4",
        accent && "border-l-[3px]",
        className,
      )}
      style={accent ? { borderLeftColor: EDGE[accent] } : undefined}
    >
      {!bare && (title || right) && (
        <header className="mb-3 flex items-center justify-between gap-2">
          {title && (
            <h2 className="text-base font-semibold text-text">{title}</h2>
          )}
          {right}
        </header>
      )}
      {children}
    </section>
  );
}
