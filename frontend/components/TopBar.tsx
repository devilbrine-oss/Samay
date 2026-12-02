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
    <header className="sticky top-0 z-40 flex h-16 items-center gap-3 border-b border-border bg-panel px-4">
      <button
        type="button"
        onClick={onToggleSidebar}
        aria-label="Toggle navigation"
        className="grid h-10 w-10 place-items-center rounded border border-input text-muted transition-colors hover:text-text focus-ring lg:hidden"
      >
        ☰
      </button>

      <div className="flex items-center gap-2.5">
        <span aria-hidden className="grid h-9 w-9 place-items-center rounded border border-border bg-panel-2 text-accent">
          <svg viewBox="0 0 20 20" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
            <path d="M2 12h2.6l1.9-6.4L9.4 16l2.3-9 1.7 5H18" />
          </svg>
        </span>
        <span className="flex flex-col leading-tight">
          <span className="text-base font-semibold text-text">{t("app.title")}</span>
          <span className="hidden text-xs text-muted sm:block">{t("app.subtitle")}</span>
        </span>
      </div>

      <span className="ml-1 hidden items-center gap-1.5 rounded-full border border-info bg-info-soft px-3 py-1 text-xs font-semibold text-info md:inline-flex">
        <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-info" />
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
          className="hidden h-10 w-44 rounded border border-input bg-panel px-2.5 font-mono text-xs text-text placeholder:text-muted focus-ring sm:block"
        />
        <datalist id="recent-analyses">
          {ids.map((id) => <option key={id} value={id} />)}
        </datalist>

        <div role="group" aria-label="Language" className="flex overflow-hidden rounded border border-input text-xs">
          {(["en", "ne"] as const).map((l) => (
            <button
              key={l}
              type="button"
              onClick={() => setLang(l)}
              aria-pressed={lang === l}
              className={clsx(
                "min-h-[40px] px-3 font-semibold transition-colors focus-ring",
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
