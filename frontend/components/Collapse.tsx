import type { ReactNode } from "react";

// Collapsed by default; the header keeps the one number that decides whether
// the section is worth opening.
export function Collapse({ title, value, children, defaultOpen = false }: {
  title: string;
  value: string;
  children: ReactNode;
  defaultOpen?: boolean;
}): JSX.Element {
  return (
    <details open={defaultOpen} className="rounded border border-border bg-panel">
      <summary className="flex min-h-[44px] cursor-pointer list-none items-center justify-between gap-3 px-4 py-3 focus-ring">
        <span className="text-base font-semibold text-text">{title}</span>
        <span className="shrink-0 font-mono text-sm tabular-nums text-muted">{value}</span>
      </summary>
      <div className="border-t border-border p-3">{children}</div>
    </details>
  );
}
