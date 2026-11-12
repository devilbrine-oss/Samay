"use client";
import { useState } from "react";
import { useT } from "@/lib/i18n";

export function LimitationsPanel({ items, defaultOpen = false }: {
  items: string[]; defaultOpen?: boolean;
}): JSX.Element {
  const { t } = useT();
  const [open, setOpen] = useState(defaultOpen);
  return (
    <section className="rounded-lg border border-border bg-panel">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="flex w-full items-center justify-between px-4 py-3 text-left text-sm font-semibold text-warn focus-ring"
      >
        <span>{t("limitations.title")}</span>
        <span aria-hidden className="font-mono text-muted">{open ? "−" : "+"}</span>
      </button>
      {open && (
        <ul className="list-disc space-y-1 border-t border-border px-6 py-3 text-sm text-muted">
          {items.length === 0 ? <li>—</li> : items.map((it, i) => <li key={i}>{it}</li>)}
        </ul>
      )}
    </section>
  );
}
