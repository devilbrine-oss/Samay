import Link from "next/link";
import type { ReactNode } from "react";

export function EmptyState({ title, children, action }: {
  title: string;
  children?: ReactNode;
  action?: { label: string; href: string };
}): JSX.Element {
  return (
    <div className="flex flex-col items-center justify-center rounded-lg border border-dashed border-border bg-panel px-6 py-16 text-center">
      <div className="text-lg font-semibold text-text">{title}</div>
      {children && <div className="mt-2 max-w-md text-sm text-muted">{children}</div>}
      {action && (
        <Link
          href={action.href}
          className="mt-4 inline-flex min-h-[40px] items-center rounded border border-accent px-4 text-sm font-semibold text-accent hover:bg-accent-soft focus-ring"
        >
          {action.label}
        </Link>
      )}
    </div>
  );
}
