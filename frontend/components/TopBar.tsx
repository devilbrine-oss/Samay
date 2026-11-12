"use client";
import { useEffect, useState } from "react";
import clsx from "clsx";
import { useT, setLang } from "@/lib/i18n";
import { readRecentIds } from "@/lib/useAnalysis";

export function TopBar({ onToggleSidebar, analysisId, onSelectAnalysis }: {
  onToggleSidebar: () => void;
  analysisId: string | null;
  onSelectAnalysis: (id: string) => void;
}): JSX.Element {
  const { t, lang } = useT();
  const [ids, setIds] = useState<string[]>([]);
  useEffect(() => setIds(readRecentIds()), [analysisId]);

  return (
    <header className="sticky top-0 z-40 flex h-16 items-center gap-3 border-b border-border bg-panel/85 px-4 backdrop-blur-md">
      <button
        type="button"
        onClick={onToggleSidebar}
        aria-label="Toggle navigation"
        className="rounded-lg border border-border px-2 py-1 text-muted transition-colors hover:text-text focus-ring lg:hidden"
      >
        ☰
      </button>

      <div className="flex items-center gap-2.5">
        <span aria-hidden className="grid h-8 w-8 place-items-center rounded-lg border border-accent/40 bg-accent/10 glow-accent">
          <svg viewBox="0 0 20 20" width="17" height="17" fill="none" stroke="#22D3EE" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
            <path d="M2 12h2.6l1.9-6.4L9.4 16l2.3-9 1.7 5H18" />
          </svg>
        </span>
        <span className="flex flex-col leading-none">
          <span className="text-base font-bold tracking-[0.16em] text-text text-glow">{t("app.title")}</span>
          <span className="hidden text-[10px] uppercase tracking-[0.14em] text-muted sm:block">{t("app.subtitle")}</span>
        </span>
      </div>

      <span className="ml-1 hidden items-center gap-1.5 rounded-full border border-ok/50 bg-ok/10 px-2.5 py-1 text-[10px] font-semibold uppercase tracking-[0.12em] text-ok md:inline-flex">
        <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-ok animate-pulseDot" />
        {t("common.localOffline")}
      </span>

      <div className="ml-auto flex items-center gap-2">
        <label className="sr-only" htmlFor="analysis-select">Active analysis</label>
        <input
          id="analysis-select"
          list="recent-analyses"
          value={analysisId ?? ""}
          onChange={(e) => onSelectAnalysis(e.target.value)}
          placeholder="AN-…"
          spellCheck={false}
          className="hidden w-44 rounded-lg border border-border bg-panel-2 px-2.5 py-1.5 font-mono text-xs text-text placeholder:text-muted/60 focus-ring sm:block"
        />
        <datalist id="recent-analyses">
          {ids.map((id) => <option key={id} value={id} />)}
        </datalist>

        <div role="group" aria-label="Language" className="flex overflow-hidden rounded-lg border border-border text-xs">
          {(["en", "ne"] as const).map((l) => (
            <button
              key={l}
              type="button"
              onClick={() => setLang(l)}
              aria-pressed={lang === l}
              className={clsx(
                "px-2.5 py-1.5 font-semibold transition-colors focus-ring",
                lang === l ? "bg-accent text-bg" : "text-muted hover:text-text",
              )}
            >
              {l === "en" ? "EN" : "नेपाली"}
            </button>
          ))}
        </div>
      </div>
    </header>
  );
}
