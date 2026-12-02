"use client";
import { useId, useState } from "react";
import { useT } from "@/lib/i18n";

// A "?" that explains a number without moving the layout. Works on hover,
// keyboard focus and tap, and can hand the reader to the glossary entry.
export function InfoTip({ label, children, glossary }: {
  label: string;
  children: string;
  glossary?: string;
}): JSX.Element {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const id = useId();

  const openGlossary = (): void => {
    setOpen(false);
    window.dispatchEvent(new CustomEvent<string>("samay-glossary", { detail: glossary ?? "" }));
  };

  return (
    <span className="relative inline-flex">
      <button
        type="button"
        aria-label={label}
        aria-expanded={open}
        aria-describedby={open ? id : undefined}
        onClick={() => setOpen((o) => !o)}
        onMouseEnter={() => setOpen(true)}
        onMouseLeave={() => setOpen(false)}
        onFocus={() => setOpen(true)}
        onBlur={() => setOpen(false)}
        className="grid h-5 w-5 shrink-0 place-items-center rounded-full border border-input font-mono text-xs text-muted hover:border-accent hover:text-text focus-ring"
      >
        ?
      </button>
      {open && (
        <span
          role="tooltip"
          id={id}
          className="absolute left-0 top-6 z-40 w-60 rounded border border-border bg-panel p-2 text-xs leading-relaxed text-text shadow-lg"
        >
          {children}
          {glossary && (
            <button
              type="button"
              onClick={openGlossary}
              className="mt-1 block text-xs font-semibold text-accent underline focus-ring"
            >
              {t("glossary.open")}
            </button>
          )}
        </span>
      )}
    </span>
  );
}
