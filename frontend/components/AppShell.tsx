"use client";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { usePathname } from "next/navigation";
import { Sidebar } from "@/components/Sidebar";
import { Brand, TopBar } from "@/components/TopBar";
import { CaseMenu } from "@/components/CaseMenu";
import { CaseStrip } from "@/components/CaseStrip";
import { GlossaryDrawer } from "@/components/GlossaryDrawer";
import { LangToggle } from "@/components/LangToggle";
import { useAnalysis } from "@/lib/useAnalysis";
import { useT } from "@/lib/i18n";

// The investigation pages carry the case strip; the front door does not.
const STRIP_ROUTES = ["/extraction", "/matching", "/edits", "/reports"];

export function AppShell({ children }: { children: ReactNode }): JSX.Element {
  const pathname = usePathname();
  const { t } = useT();
  const [navOpen, setNavOpen] = useState(false);
  const [glossaryOpen, setGlossaryOpen] = useState(false);
  const [glossaryTerm, setGlossaryTerm] = useState<string | null>(null);
  const { analysisId, setAnalysisId, final, quality, extraction, match, edits } = useAnalysis();
  const navButtonRef = useRef<HTMLButtonElement>(null);

  // A drawer is a temporary overlay: it always closes when the route changes.
  useEffect(() => {
    setNavOpen(false);
  }, [pathname]);

  // InfoTips can ask for one glossary entry instead of a tooltip alone.
  useEffect(() => {
    const onOpen = (e: Event): void => {
      const term = (e as CustomEvent<string | null>).detail ?? null;
      setGlossaryTerm(term);
      setGlossaryOpen(true);
    };
    window.addEventListener("samay-glossary", onOpen);
    return () => window.removeEventListener("samay-glossary", onOpen);
  }, []);

  useEffect(() => {
    if (!navOpen) return;
    const onKey = (e: KeyboardEvent): void => {
      if (e.key === "Escape") {
        setNavOpen(false);
        navButtonRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navOpen]);

  const closeNav = (): void => {
    setNavOpen(false);
    navButtonRef.current?.focus();
  };

  return (
    <div className="flex min-h-screen flex-col bg-bg text-text">
      <TopBar
        navOpen={navOpen}
        onToggleNav={() => setNavOpen((o) => !o)}
        navButtonRef={navButtonRef}
        analysisId={analysisId}
        currentFinal={final}
        onSelectAnalysis={setAnalysisId}
        onOpenGlossary={() => setGlossaryOpen(true)}
      />

      <div className="flex flex-1">
        <div className="hidden shrink-0 border-r border-border bg-sidebar lg:sticky lg:top-16 lg:block lg:h-[calc(100vh-4rem)] lg:w-60 lg:overflow-y-auto">
          <Sidebar />
        </div>

        {navOpen && (
          <div className="fixed inset-0 z-50 flex lg:hidden">
            <button
              type="button"
              aria-label={t("nav.close")}
              tabIndex={-1}
              onClick={closeNav}
              className="scrim absolute inset-0"
            />
            <div
              role="dialog"
              aria-modal="true"
              aria-label={t("nav.open")}
              className="relative flex h-full w-72 max-w-[85vw] flex-col overflow-y-auto border-r border-border bg-sidebar"
            >
              <div className="flex items-center justify-between gap-2 border-b border-border px-3 py-2">
                <Brand />
                <button
                  type="button"
                  onClick={closeNav}
                  aria-label={t("nav.close")}
                  className="grid h-10 w-10 shrink-0 place-items-center rounded border border-input text-muted hover:text-text focus-ring"
                >
                  <svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden>
                    <path d="M5 5l10 10M15 5 5 15" />
                  </svg>
                </button>
              </div>

              <div className="space-y-2 border-b border-border p-3">
                <p className="text-xs font-semibold uppercase tracking-wide text-muted">{t("case.current")}</p>
                <CaseMenu
                  analysisId={analysisId}
                  current={final}
                  onSelect={(id) => { setAnalysisId(id); closeNav(); }}
                  panelAlign="left"
                />
                <LangToggle />
              </div>

              <Sidebar onNavigate={closeNav} />
            </div>
          </div>
        )}

        <div className="flex min-w-0 flex-1 flex-col">
          {STRIP_ROUTES.includes(pathname) && (
            <CaseStrip
              analysisId={analysisId}
              final={final}
              quality={quality}
              extraction={extraction}
              match={match}
              edits={edits}
            />
          )}

          <main className="mx-auto w-full max-w-[1280px] flex-1 p-4 lg:p-6">
            <div key={pathname} className="page-fade">{children}</div>
          </main>
        </div>
      </div>

      <GlossaryDrawer
        open={glossaryOpen}
        focusTerm={glossaryTerm}
        onClose={() => { setGlossaryOpen(false); setGlossaryTerm(null); }}
      />
    </div>
  );
}
