"use client";
import clsx from "clsx";
import { useT } from "@/lib/i18n";
import { CaseMenu } from "@/components/CaseMenu";
import { LangToggle } from "@/components/LangToggle";
import type { FinalResult } from "@/lib/schemas";

function BrandMark(): JSX.Element {
  return (
    <span aria-hidden className="grid h-9 w-9 shrink-0 place-items-center rounded border border-border bg-panel-2 text-accent">
      <svg viewBox="0 0 20 20" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
        <path d="M2 12h2.6l1.9-6.4L9.4 16l2.3-9 1.7 5H18" />
      </svg>
    </span>
  );
}

export function Brand(): JSX.Element {
  const { t } = useT();
  return (
    <div className="flex min-w-0 items-center gap-2.5">
      <BrandMark />
      <span className="flex min-w-0 flex-col leading-tight">
        <span className="flex items-baseline gap-2">
          <span className="text-base font-semibold text-text">{t("app.title")}</span>
          <span className="text-xs text-muted">{t("app.wordmarkNe")}</span>
        </span>
        <span className="truncate text-xs text-muted">{t("app.subtitle")}</span>
      </span>
    </div>
  );
}

export function TopBar({
  navOpen,
  onToggleNav,
  navButtonRef,
  analysisId,
  currentFinal,
  onSelectAnalysis,
  onOpenGlossary,
}: {
  navOpen: boolean;
  onToggleNav: () => void;
  navButtonRef?: React.Ref<HTMLButtonElement>;
  analysisId: string | null;
  currentFinal: FinalResult | null;
  onSelectAnalysis: (id: string) => void;
  onOpenGlossary: () => void;
}): JSX.Element {
  const { t } = useT();

  return (
    <header className="sticky top-0 z-40 flex h-16 items-center gap-3 border-b border-border bg-panel px-4">
      <button
        ref={navButtonRef}
        type="button"
        onClick={onToggleNav}
        aria-expanded={navOpen}
        aria-label={navOpen ? t("nav.close") : t("nav.open")}
        className="grid h-10 w-10 shrink-0 place-items-center rounded border border-input text-text hover:border-accent focus-ring lg:hidden"
      >
        <svg viewBox="0 0 20 20" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden>
          {navOpen
            ? <path d="M5 5l10 10M15 5 5 15" />
            : <path d="M3 6h14M3 10h14M3 14h14" />}
        </svg>
      </button>

      <Brand />

      <span className="ml-1 hidden items-center gap-1.5 rounded-full border border-ok bg-ok-soft px-3 py-1 text-xs font-semibold text-ok sm:inline-flex">
        <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-ok" />
        {t("common.localOffline")}
      </span>

      <div className="ml-auto flex items-center gap-2">
        <div className="hidden lg:block">
          <CaseMenu analysisId={analysisId} current={currentFinal} onSelect={onSelectAnalysis} />
        </div>

        <button
          type="button"
          onClick={onOpenGlossary}
          aria-label={t("glossary.open")}
          aria-haspopup="dialog"
          className="grid h-10 w-10 shrink-0 place-items-center rounded-full border border-input font-semibold text-muted hover:border-accent hover:text-text focus-ring"
        >
          ?
        </button>

        <LangToggle className={clsx("shrink-0")} />
      </div>
    </header>
  );
}
