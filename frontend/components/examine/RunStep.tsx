"use client";
import { useT } from "@/lib/i18n";

export interface MissingItem {
  key: "consent" | "recording" | "reference";
  target: string;
}

// A disabled button that says nothing is the same as no button. The summary
// reads the choices back, and every blocker links to the step that owns it.
export function RunStep({
  fileLabel, claimLabel, referenceLabel, missing, running, locked, onRun,
}: {
  fileLabel: string | null;
  claimLabel: string;
  referenceLabel: string | null;
  missing: MissingItem[];
  running: boolean;
  locked: boolean;
  onRun: () => void;
}): JSX.Element {
  const { t } = useT();
  const canRun = missing.length === 0 && !running && !locked;

  return (
    <div className="space-y-3">
      <dl className="divide-y divide-border text-sm">
        <div className="flex flex-wrap justify-between gap-2 py-2">
          <dt className="text-muted">{t("examine.run.file")}</dt>
          <dd className="max-w-[60%] truncate text-right text-text">{fileLabel ?? "—"}</dd>
        </div>
        <div className="flex flex-wrap justify-between gap-2 py-2">
          <dt className="text-muted">{t("examine.run.claim")}</dt>
          <dd className="max-w-[60%] text-right font-mono text-xs text-text">{claimLabel}</dd>
        </div>
        <div className="flex flex-wrap justify-between gap-2 py-2">
          <dt className="text-muted">{t("examine.run.reference")}</dt>
          <dd className="max-w-[60%] truncate text-right font-mono text-xs text-text">{referenceLabel ?? "—"}</dd>
        </div>
      </dl>

      <button
        type="button"
        onClick={onRun}
        disabled={!canRun}
        className="min-h-[44px] w-full rounded bg-accent px-4 py-2.5 text-sm font-semibold text-bg hover:bg-accent-hover focus-ring disabled:cursor-not-allowed disabled:opacity-40"
      >
        {running ? t("examine.run.running") : t("examine.run.start")}
      </button>

      {missing.length > 0 && (
        <div className="text-sm">
          <p className="text-muted">{t("examine.run.missing")}</p>
          <ul className="mt-1 space-y-1">
            {missing.map((item) => (
              <li key={item.key}>
                <a
                  href={item.target}
                  className="inline-flex min-h-[32px] items-center gap-1.5 rounded text-accent underline underline-offset-2 focus-ring"
                >
                  <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden>
                    <path d="M6 3 3 8l3 5M3 8h6" />
                  </svg>
                  {t(`examine.run.missing.${item.key}`)}
                </a>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
