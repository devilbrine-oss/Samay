"use client";
import { useEffect, useRef } from "react";
import { useT, type TKey } from "@/lib/i18n";

const TERMS: Array<{ id: string; term: TKey; body: TKey }> = [
  { id: "enf", term: "glossary.enf.term", body: "glossary.enf.body" },
  { id: "referenceTrace", term: "glossary.referenceTrace.term", body: "glossary.referenceTrace.body" },
  { id: "qualityGate", term: "glossary.qualityGate.term", body: "glossary.qualityGate.body" },
  { id: "correlation", term: "glossary.correlation.term", body: "glossary.correlation.body" },
  { id: "pValue", term: "glossary.pValue.term", body: "glossary.pValue.body" },
  { id: "candidate", term: "glossary.candidate.term", body: "glossary.candidate.body" },
  { id: "uncertainty", term: "glossary.uncertainty.term", body: "glossary.uncertainty.body" },
  { id: "editIndicators", term: "glossary.editIndicators.term", body: "glossary.editIndicators.body" },
  { id: "inconclusive", term: "glossary.inconclusive.term", body: "glossary.inconclusive.body" },
  { id: "dataKinds", term: "glossary.dataKinds.term", body: "glossary.dataKinds.body" },
  { id: "hash", term: "glossary.hash.term", body: "glossary.hash.body" },
];

export function GlossaryDrawer({ open, focusTerm = null, onClose }: {
  open: boolean;
  focusTerm?: string | null;
  onClose: () => void;
}): JSX.Element | null {
  const { t } = useT();
  const headingRef = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (!open) return;
    headingRef.current?.focus();
    const target = focusTerm ? document.getElementById(`glossary-${focusTerm}`) : null;
    target?.scrollIntoView({ block: "center" });
    const onKey = (e: KeyboardEvent): void => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose, focusTerm]);

  if (!open) return null;

  return (
    <div className="fixed inset-0 z-[60] flex justify-end">
      <button type="button" aria-label={t("glossary.close")} onClick={onClose} className="scrim absolute inset-0" tabIndex={-1} />
      <aside
        role="dialog"
        aria-modal="true"
        aria-labelledby="glossary-title"
        className="relative h-full w-full max-w-md overflow-y-auto border-l border-border bg-panel p-5 shadow-xl"
      >
        <div className="flex items-start justify-between gap-3">
          <h2
            id="glossary-title"
            ref={headingRef}
            tabIndex={-1}
            className="text-lg font-semibold text-text outline-none"
          >
            {t("glossary.title")}
          </h2>
          <button
            type="button"
            onClick={onClose}
            aria-label={t("glossary.close")}
            className="grid h-10 w-10 shrink-0 place-items-center rounded border border-input text-muted hover:text-text focus-ring"
          >
            <svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden>
              <path d="M5 5l10 10M15 5 5 15" />
            </svg>
          </button>
        </div>

        <p className="mt-2 text-sm leading-relaxed text-muted">{t("glossary.intro")}</p>

        <dl className="mt-4 space-y-4">
          {TERMS.map(({ id, term, body }) => (
            <div key={term} id={`glossary-${id}`}>
              <dt className="text-sm font-semibold text-text">{t(term)}</dt>
              <dd className="mt-1 text-sm leading-relaxed text-muted">{t(body)}</dd>
            </div>
          ))}
        </dl>
      </aside>
    </div>
  );
}
