"use client";
import clsx from "clsx";
import { setLang, useT } from "@/lib/i18n";
import { useReportT } from "@/lib/i18n_science";

export function LanguageToggleReport(): JSX.Element {
  const { lang } = useT();
  const { t } = useReportT();
  return (
    <div className="no-print flex items-center gap-2" data-testid="report-lang-toggle">
      <span className="text-[10px] uppercase tracking-[0.14em] text-muted">{t("report.language")}</span>
      <div
        role="group"
        aria-label={t("report.language")}
        className="flex overflow-hidden rounded-lg border border-border text-xs"
      >
        {(["en", "ne"] as const).map((l) => (
          <button
            key={l}
            type="button"
            data-testid={`report-lang-${l}`}
            onClick={() => setLang(l)}
            aria-pressed={lang === l}
            className={clsx(
              "px-3 py-1.5 font-semibold transition-colors focus-ring",
              lang === l ? "bg-accent text-bg" : "text-muted hover:text-text",
            )}
          >
            {l === "en" ? "EN" : "नेपाली"}
          </button>
        ))}
      </div>
    </div>
  );
}
