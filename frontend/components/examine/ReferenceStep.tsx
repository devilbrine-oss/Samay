"use client";
import clsx from "clsx";
import type { ReferenceSessionInfo } from "@/lib/schemas";
import { useT } from "@/lib/i18n";
import { formatUtc } from "@/lib/format";
import { DataKindBadge } from "@/components/DataKindBadge";

// A path was the only way to choose a reference; the recorded sessions already
// know what they are, so they are offered as cards with a manual escape hatch.
export function ReferenceStep({
  sessions, value, onChange, scenarioLabel, disabled,
}: {
  sessions: ReferenceSessionInfo[];
  value: string;
  onChange: (path: string) => void;
  scenarioLabel?: string | null;
  disabled?: boolean;
}): JSX.Element {
  const { t } = useT();
  const selected = sessions.find((s) => s.path === value) ?? null;
  const synthetic = selected?.data_kind === "synthetic";

  return (
    <div className="space-y-3">
      {scenarioLabel && (
        <p className="text-xs text-muted">
          {t("examine.reference.fromScenario")}{" "}
          <span className="font-medium text-text">{scenarioLabel}</span>
        </p>
      )}

      {synthetic && (
        <p className="border border-warn bg-warn-soft px-3 py-2 text-sm text-warn">
          {t("examine.reference.syntheticNote")}
        </p>
      )}

      <fieldset disabled={disabled}>
        <legend className="text-sm font-medium text-text">{t("examine.reference.pick")}</legend>

        {sessions.length === 0 ? (
          <p className="mt-1 text-sm text-muted">{t("examine.reference.none")}</p>
        ) : (
          <div className="mt-2 grid grid-cols-1 gap-2">
            {sessions.map((s) => (
              <label
                key={s.session_id}
                className={clsx(
                  "flex cursor-pointer items-start gap-2.5 rounded border p-3 transition-colors",
                  value === s.path
                    ? "border-accent bg-accent-soft"
                    : "border-border hover:bg-panel-2",
                  disabled && "cursor-not-allowed opacity-60",
                )}
              >
                <input
                  type="radio"
                  name="reference-session"
                  value={s.path}
                  checked={value === s.path}
                  onChange={() => onChange(s.path)}
                  className="mt-1 h-4 w-4 shrink-0 accent-accent focus-ring"
                />
                <span className="min-w-0 flex-1">
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="truncate font-mono text-sm text-text">{s.session_id}</span>
                    <DataKindBadge kind={s.data_kind} />
                  </span>
                  <span className="mt-1 block font-mono text-xs text-muted">
                    {formatUtc(s.start_utc)} → {formatUtc(s.end_utc)} · {s.n_blocks} blocks · {s.n_gaps} gaps
                  </span>
                </span>
              </label>
            ))}
          </div>
        )}
      </fieldset>

      <details className="rounded border border-border">
        <summary className="min-h-[40px] cursor-pointer select-none px-3 py-2 text-sm font-medium text-text focus-ring">
          {t("examine.reference.manual")}
        </summary>
        <div className="border-t border-border p-3">
          <label className="sr-only" htmlFor="reference-path">{t("examine.reference.manual")}</label>
          <input
            id="reference-path"
            type="text"
            value={value}
            disabled={disabled}
            onChange={(e) => onChange(e.target.value)}
            list="reference-sources"
            placeholder="datasets/reference/… or .csv"
            spellCheck={false}
            className="h-10 w-full rounded border border-input bg-panel px-2 font-mono text-sm text-text focus-ring disabled:opacity-40"
          />
          <datalist id="reference-sources">
            {sessions.map((s) => (
              <option key={s.session_id} value={s.path}>{s.session_id} · {s.data_kind}</option>
            ))}
          </datalist>
        </div>
      </details>
    </div>
  );
}
