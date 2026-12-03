"use client";
import Link from "next/link";
import type { ReasonCode, Status } from "@/lib/schemas";
import { useT, type TKey } from "@/lib/i18n";
import { formatUtc } from "@/lib/format";
import { StatusBadge } from "@/components/StatusBadge";

// Advice has to answer the code that stopped the run: "record closer to a mains
// device" is useless when the file could not be decoded at all.
const ADVICE: Array<{ codes: ReasonCode[]; keys: TKey[] }> = [
  {
    codes: ["DECODE_FAILURE"],
    keys: ["examine.result.try.decode.1", "examine.result.try.decode.2", "examine.result.try.decode.3"],
  },
  {
    codes: ["INVALID_INPUT"],
    keys: ["examine.result.try.input.1", "examine.result.try.input.2", "examine.result.try.input.3"],
  },
  {
    codes: ["SHORT_DURATION"],
    keys: ["examine.result.try.short.1", "examine.result.try.short.2", "examine.result.try.short.3"],
  },
  {
    codes: [
      "REFERENCE_MISSING", "REFERENCE_COVERAGE_INSUFFICIENT", "REFERENCE_QUALITY_FAILED",
      "REFERENCE_CLOCK_UNCERTAIN", "SEARCH_NOT_RUN", "NULL_UNAVAILABLE",
    ],
    keys: ["examine.result.try.reference.1", "examine.result.try.reference.2", "examine.result.try.reference.3"],
  },
];

const HUM_ADVICE: TKey[] = ["examine.result.try.1", "examine.result.try.2", "examine.result.try.3"];

function adviceKeys(codes: ReasonCode[]): TKey[] {
  return ADVICE.find((group) => group.codes.some((c) => codes.includes(c)))?.keys ?? HUM_ADVICE;
}

// The run ends here, in place. A redirect to a page that says "no match result
// yet" told the examiner nothing about why it stopped.
export function ResultCard({
  status, reasonCodes, intervalUtc, uncertaintyMs, uncertaintyStatus, early, onOpen,
}: {
  status: Status;
  reasonCodes: ReasonCode[];
  intervalUtc: [string, string] | null;
  uncertaintyMs: number | null;
  uncertaintyStatus: "uncalibrated" | "calibrated";
  early: boolean;
  onOpen: (route: "/matching" | "/edits" | "/reports") => void;
}): JSX.Element {
  const { t } = useT();

  return (
    <section className="rounded border border-border bg-panel">
      <header className="border-b border-border px-4 py-3">
        <h2 className="text-base font-semibold text-text">{t("examine.result.title")}</h2>
      </header>

      <div className="space-y-3 p-4">
        {early && <p className="text-sm font-medium text-warn">{t("examine.result.early")}</p>}

        <StatusBadge status={status} />

        <p className="text-sm leading-relaxed text-text">
          {t(`home.case.summary.${status}` as TKey)}
        </p>

        {intervalUtc && (
          <div>
            <p className="text-xs text-muted">{t("examine.result.interval")}</p>
            <p className="font-mono text-sm text-text">
              {formatUtc(intervalUtc[0])} → {formatUtc(intervalUtc[1])}
            </p>
            <p className="text-xs text-muted">
              {t("examine.result.uncertainty")}:{" "}
              <span className="font-mono">
                {uncertaintyMs !== null ? `± ${uncertaintyMs.toFixed(0)} ms` : t("common.none")}
              </span>{" "}
              · {uncertaintyStatus}
            </p>
          </div>
        )}

        {reasonCodes.length > 0 && (
          <p className="text-xs text-muted">
            {t("examine.result.codes")}: <span className="font-mono">{reasonCodes.join(", ")}</span>
          </p>
        )}

        {early ? (
          <div>
            <p className="text-sm font-semibold text-text">{t("examine.result.whatToTry")}</p>
            <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-muted">
              {adviceKeys(reasonCodes).map((key) => <li key={key}>{t(key)}</li>)}
            </ul>
            <Link
              href="/record-guide"
              className="mt-2 inline-flex min-h-[32px] items-center text-sm font-semibold text-accent underline focus-ring"
            >
              {t("guide.record.link")}
            </Link>
          </div>
        ) : (
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => onOpen("/matching")}
              className="min-h-[40px] rounded bg-accent px-4 text-sm font-semibold text-bg hover:bg-accent-hover focus-ring"
            >
              {t("examine.result.match")}
            </button>
            <button
              type="button"
              onClick={() => onOpen("/edits")}
              className="min-h-[40px] rounded border border-input px-4 text-sm font-medium text-text hover:bg-panel-2 focus-ring"
            >
              {t("examine.result.edits")}
            </button>
            <button
              type="button"
              onClick={() => onOpen("/reports")}
              className="min-h-[40px] rounded border border-input px-4 text-sm font-medium text-text hover:bg-panel-2 focus-ring"
            >
              {t("examine.result.report")}
            </button>
          </div>
        )}
      </div>
    </section>
  );
}
