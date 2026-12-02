"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import clsx from "clsx";
import { getFinal, listEvidence, tryGet } from "@/lib/api";
import { readRecentIds } from "@/lib/useAnalysis";
import { formatKathmandu } from "@/lib/format";
import { useT } from "@/lib/i18n";
import type { FinalResult } from "@/lib/schemas";
import { StatusBadge } from "@/components/StatusBadge";

interface CaseRow {
  id: string;
  final: FinalResult | null;
  filename: string | null;
}

// Replaces the raw "AN-…" text box: a named case with its verdict and Nepal
// time, plus a paste field for people who already hold an analysis ID.
export function CaseMenu({
  analysisId,
  current,
  onSelect,
  panelAlign = "right",
}: {
  analysisId: string | null;
  current: FinalResult | null;
  onSelect: (id: string) => void;
  panelAlign?: "left" | "right";
}): JSX.Element {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const [rows, setRows] = useState<CaseRow[]>([]);
  const [loading, setLoading] = useState(false);
  const [pasting, setPasting] = useState(false);
  const [pasteId, setPasteId] = useState("");
  const wrapRef = useRef<HTMLDivElement>(null);

  const label = current?.evidence_id ?? analysisId ?? t("case.current");

  const load = useCallback(async (): Promise<void> => {
    const ids = readRecentIds();
    if (ids.length === 0) {
      setRows([]);
      return;
    }
    setLoading(true);
    try {
      const [evidence, finals] = await Promise.all([
        tryGet(() => listEvidence(50)),
        Promise.all(ids.map((id) => tryGet(() => getFinal(id)))),
      ]);
      const names = new Map<string, string>();
      for (const item of evidence ?? []) names.set(item.evidence_id, item.original_filename);
      setRows(ids.map((id, i) => {
        const final = finals[i];
        return { id, final, filename: final ? names.get(final.evidence_id) ?? null : null };
      }));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!open) return;
    void load();
    const onDown = (e: MouseEvent): void => {
      if (wrapRef.current && !wrapRef.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent): void => {
      if (e.key === "Escape") setOpen(false);
    };
    document.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [open, load, analysisId]);

  const select = (id: string): void => {
    const trimmed = id.trim();
    if (!trimmed) return;
    onSelect(trimmed);
    setOpen(false);
    setPasting(false);
    setPasteId("");
  };

  return (
    <div ref={wrapRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-haspopup="dialog"
        className="flex min-h-[40px] max-w-[16rem] items-center gap-2 rounded border border-input bg-panel px-3 text-left text-sm text-text hover:border-accent focus-ring"
      >
        <span className="truncate">{label}</span>
        <svg viewBox="0 0 20 20" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden className="shrink-0 text-muted">
          <path d="M5 8l5 5 5-5" />
        </svg>
      </button>

      {open && (
        <div
          role="dialog"
          aria-label={t("case.recent")}
          className={clsx(
            "absolute top-full z-50 mt-2 w-[min(92vw,26rem)] rounded border border-border bg-panel p-2 shadow-lg",
            panelAlign === "right" ? "right-0" : "left-0",
          )}
        >
          <p className="px-2 pb-1 text-xs font-semibold text-muted">{t("case.recent")}</p>

          {loading && <p className="px-2 py-2 text-sm text-muted">{t("common.loading")}</p>}
          {!loading && rows.length === 0 && <p className="px-2 py-2 text-sm text-muted">{t("case.none")}</p>}

          <ul className="max-h-80 overflow-y-auto">
            {rows.map((row) => (
              <li key={row.id}>
                <button
                  type="button"
                  onClick={() => select(row.id)}
                  aria-current={row.id === analysisId ? "true" : undefined}
                  className={clsx(
                    "w-full rounded px-2 py-2 text-left transition-colors focus-ring",
                    row.id === analysisId ? "bg-accent-soft" : "hover:bg-panel-2",
                  )}
                >
                  <span className="block truncate text-sm font-medium text-text">
                    {row.filename ?? row.final?.evidence_id ?? row.id}
                  </span>
                  <span className="mt-1 flex flex-wrap items-center gap-2">
                    {row.final && <StatusBadge status={row.final.status} />}
                    <span className="font-mono text-xs text-muted">{formatKathmandu(row.final?.created_utc)}</span>
                  </span>
                  <span className="mt-0.5 block truncate font-mono text-xs text-muted">{row.id}</span>
                </button>
              </li>
            ))}
          </ul>

          <div className="mt-2 border-t border-border pt-2">
            {pasting ? (
              <div className="flex items-center gap-2">
                <label className="sr-only" htmlFor="case-paste">{t("case.paste")}</label>
                <input
                  id="case-paste"
                  value={pasteId}
                  onChange={(e) => setPasteId(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter") select(pasteId); }}
                  placeholder="AN-…"
                  spellCheck={false}
                  autoFocus
                  className="h-10 min-w-0 flex-1 rounded border border-input bg-panel px-2 font-mono text-xs text-text focus-ring"
                />
                <button
                  type="button"
                  onClick={() => select(pasteId)}
                  disabled={!pasteId.trim()}
                  className="min-h-[40px] rounded bg-accent px-3 text-sm font-semibold text-bg hover:bg-accent-hover focus-ring disabled:opacity-40"
                >
                  {t("case.pasteOpen")}
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => setPasting(true)}
                className="min-h-[40px] w-full rounded px-2 text-left text-sm text-muted hover:bg-panel-2 hover:text-text focus-ring"
              >
                {t("case.paste")}
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
