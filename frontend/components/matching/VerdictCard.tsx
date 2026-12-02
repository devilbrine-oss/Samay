"use client";
import type { DataKind, FinalResult, MatchResult } from "@/lib/schemas";
import { Card } from "@/components/Card";
import { DataKindBadge } from "@/components/DataKindBadge";
import { InfoTip } from "@/components/InfoTip";
import { StatusBadge } from "@/components/StatusBadge";
import { TimeAxis } from "@/components/matching/TimeAxis";
import { useT, type TKey } from "@/lib/i18n";
import { reasonLabels } from "@/lib/i18n_science";
import { useState } from "react";
import { fmtNullable, fmtP, formatKathmandu, formatUtc } from "@/lib/format";

type Interval = readonly [string, string] | null;

function offsetSeconds(claimed: Interval, candidate: Interval): number | null {
  if (!claimed || !candidate) return null;
  const a = Date.parse(claimed[0]);
  const b = Date.parse(candidate[0]);
  if (!Number.isFinite(a) || !Number.isFinite(b)) return null;
  return (b - a) / 1000;
}

/** An interval is NEVER rendered without its uncertainty line. */
function IntervalBlock({
  label, interval, uncertaintyMs, status, testId, note,
}: {
  label: string;
  interval: Interval;
  uncertaintyMs: number | null;
  status: "uncalibrated" | "calibrated";
  testId: string;
  note?: string;
}): JSX.Element {
  const from = interval?.[0] ?? null;
  const to = interval?.[1] ?? null;
  return (
    <div data-testid={testId} className="rounded-lg border border-border bg-panel-2 p-3">
      <div className="text-xs uppercase tracking-[0.14em] text-muted">{label}</div>
      <div className="mt-1 font-mono text-sm tabular-nums text-text">
        {from ? formatKathmandu(from) : "—"} <span className="text-muted">→</span>{" "}
        {to ? formatKathmandu(to) : "—"}
      </div>
      <div className="mt-0.5 font-mono text-xs tabular-nums text-muted">
        {from ? formatUtc(from) : "—"} <span>→</span> {to ? formatUtc(to) : "—"}
      </div>
      <div data-testid="uncertainty-line" className="mt-1.5 text-xs font-semibold text-warn">
        ± {fmtNullable(uncertaintyMs, 0)} ms, {status === "calibrated" ? "calibrated" : "uncalibrated"}
      </div>
      {note && <div className="mt-1 text-xs leading-snug text-muted">{note}</div>}
    </div>
  );
}

/** Hover or tap reveals the raw reason code the sentence is built from. */
function ReasonChip({ code, label }: { code: string; label: string }): JSX.Element {
  const [open, setOpen] = useState(false);
  return (
    <button
      type="button"
      data-testid="reason-chip"
      title={code}
      aria-label={`${label} (${code})`}
      aria-expanded={open}
      onClick={() => setOpen((o) => !o)}
      onBlur={() => setOpen(false)}
      className="inline-flex min-h-[40px] cursor-help items-center gap-1.5 rounded-full border border-input bg-panel-2 px-3 text-[13px] text-muted transition-colors hover:border-accent hover:text-text focus-ring"
    >
      {label}
      {open && <span className="font-mono text-xs text-text">{code}</span>}
    </button>
  );
}

export function VerdictCard({
  final, match, kind,
}: {
  final: FinalResult | null;
  match: MatchResult | null;
  kind: DataKind;
}): JSX.Element {
  const { t, lang } = useT();

  const candidate = final?.candidate_interval_utc ?? match?.candidate_interval_utc ?? null;
  const claimed = final?.claimed_interval_utc ?? match?.claimed_interval_utc ?? null;
  const uncertainty = final?.timestamp_uncertainty_ms ?? match?.timestamp_uncertainty_ms ?? null;
  const status = final?.uncertainty_status ?? match?.uncertainty_status ?? "uncalibrated";
  const rho = match?.best_correlation ?? final?.correlation ?? null;
  const p = match?.empirical_p_value ?? final?.empirical_p_value ?? null;
  const M = match?.null_replicates ?? 0;
  const offset = offsetSeconds(claimed, candidate);
  const codes = final?.reason_codes ?? match?.reason_codes ?? [];
  const assessment = final?.timestamp_assessment ?? null;
  const verdictStatus = final?.status ?? null;
  const sentence = verdictStatus
    ? t(`home.case.summary.${verdictStatus}` as TKey)
    : t("matching.note.pending");

  return (
    <Card title={t("matching.verdict")} accent="accent" right={<DataKindBadge kind={kind} />}>
      <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
        <div className="min-w-0">
          {final ? (
            <div data-testid="verdict-status">
              <StatusBadge status={final.status} size="lg" />
            </div>
          ) : (
            <span className="inline-flex rounded-md border border-border px-2.5 py-1 text-sm text-muted">
              Verdict pending
            </span>
          )}
          {assessment && final && assessment !== final.status && (
            <div className="mt-3" data-testid="timestamp-assessment">
              <div className="text-xs uppercase tracking-[0.14em] text-muted">Timestamp assessment</div>
              <div className="mt-1"><StatusBadge status={assessment} /></div>
            </div>
          )}
        </div>

        <div className="grid w-full gap-2 sm:grid-cols-2 lg:max-w-[26rem]">
          <div className="rounded border border-border bg-panel-2 p-3">
            <div className="flex items-center gap-1.5">
              <span className="text-xs text-muted">{t("matching.strength")}</span>
              <InfoTip label={t("matching.strength")} glossary="correlation">{t("matching.strength.tip")}</InfoTip>
            </div>
            <div className="mt-1 font-mono text-xl tabular-nums text-text">ρ {fmtNullable(rho, 4)}</div>
          </div>
          <div className="rounded border border-border bg-panel-2 p-3">
            <div className="flex items-center gap-1.5">
              <span className="text-xs text-muted">{t("matching.chance")}</span>
              <InfoTip label={t("matching.chance")} glossary="pValue">{t("matching.chance.tip")}</InfoTip>
            </div>
            <div className="mt-1 flex items-baseline gap-2">
              <span className="font-mono text-xl tabular-nums text-text">
                {p === null ? "—" : fmtP(p, M)}
              </span>
              <span className="font-mono text-xs text-muted">
                {t("matching.m")} = {M > 0 ? M : "—"}
              </span>
            </div>
            <p className="mt-1 text-xs leading-snug text-muted">{t("matching.chance.caption")}</p>
          </div>
        </div>
      </div>

      <p className="mt-3 text-base leading-relaxed text-text" data-testid="verdict-sentence">
        {sentence}
      </p>

      {codes.length > 0 && (
        <div className="mt-2 flex flex-wrap gap-1.5" data-testid="reason-chips">
          {codes.map((code) => (
            <ReasonChip key={code} code={code} label={reasonLabels[code][lang]} />
          ))}
        </div>
      )}

      <div className="mt-4">
        <TimeAxis
          claimed={claimed}
          candidate={candidate}
          uncertaintyMs={uncertainty}
          offsetS={offset}
        />
      </div>

      <div className="mt-3 grid grid-cols-1 gap-3 lg:grid-cols-2">
        <IntervalBlock
          label={t("matching.blocks.candidate")}
          interval={candidate}
          uncertaintyMs={uncertainty}
          status={status}
          testId="candidate-interval"
          note={t("matching.blocks.candidateNote")}
        />
        <IntervalBlock
          label={t("matching.blocks.claimed")}
          interval={claimed}
          uncertaintyMs={uncertainty}
          status={status}
          testId="claimed-interval"
          note={t("matching.blocks.claimedNote")}
        />
      </div>

      {match?.p_value_unavailable_reason && (
        <p className="mt-3 rounded border border-warn bg-warn-soft px-3 py-2 text-xs text-warn">
          p-value unavailable: {match.p_value_unavailable_reason}
        </p>
      )}
    </Card>
  );
}
