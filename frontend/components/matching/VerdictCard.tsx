"use client";
import type { DataKind, FinalResult, MatchResult } from "@/lib/schemas";
import { Card } from "@/components/Card";
import { DataKindBadge } from "@/components/DataKindBadge";
import { StatusBadge } from "@/components/StatusBadge";
import { useT } from "@/lib/i18n";
import { reasonLabels } from "@/lib/i18n_science";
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
    <div data-testid={testId} className="rounded-lg border border-border bg-panel-2/50 p-3">
      <div className="text-[11px] uppercase tracking-[0.14em] text-muted">{label}</div>
      <div className="mt-1 font-mono text-sm tabular-nums text-text">
        {from ? formatUtc(from) : "—"} <span className="text-muted">→</span> {to ? formatUtc(to) : "—"}
      </div>
      <div className="font-mono text-[11px] tabular-nums text-muted">
        {from ? formatKathmandu(from) : "—"} <span>→</span> {to ? formatKathmandu(to) : "—"}
      </div>
      <div data-testid="uncertainty-line" className="mt-1.5 text-xs font-semibold text-warn">
        ± {fmtNullable(uncertaintyMs, 0)} ms, {status === "calibrated" ? "calibrated" : "uncalibrated"}
      </div>
      {note && <div className="mt-1 text-[11px] leading-snug text-muted">{note}</div>}
    </div>
  );
}

function Metric({ label, value, sub }: { label: string; value: string; sub?: string }): JSX.Element {
  return (
    <div className="rounded-lg border border-border bg-panel-2/40 px-3 py-2">
      <div className="text-[10px] uppercase tracking-[0.14em] text-muted">{label}</div>
      <div className="mt-0.5 text-right font-mono text-xl tabular-nums text-text">{value}</div>
      {sub && <div className="text-right text-[10px] text-muted">{sub}</div>}
    </div>
  );
}

export function VerdictCard({
  final, match, kind,
}: {
  final: FinalResult | null;
  match: MatchResult | null;
  kind: DataKind;
}): JSX.Element {
  const { lang } = useT();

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

  return (
    <Card title="Verdict" accent="accent" right={<DataKindBadge kind={kind} />}>
      <div className="flex flex-wrap items-start gap-4">
        <div className="min-w-0">
          {final ? (
            <div className="scale-110 origin-left" data-testid="verdict-status">
              <StatusBadge status={final.status} />
            </div>
          ) : (
            <span className="inline-flex rounded-md border border-border px-2.5 py-1 text-sm text-muted">
              Verdict pending
            </span>
          )}
          {assessment && final && assessment !== final.status && (
            <div className="mt-3" data-testid="timestamp-assessment">
              <div className="text-[10px] uppercase tracking-[0.14em] text-muted">Timestamp assessment</div>
              <div className="mt-1"><StatusBadge status={assessment} /></div>
            </div>
          )}
        </div>

        <div className="ml-auto grid grid-cols-2 gap-2 sm:grid-cols-4">
          <Metric label="Correlation ρ" value={fmtNullable(rho, 4)} />
          <Metric
            label="Empirical p"
            value={p === null ? "—" : fmtP(p, M)}
            sub={M > 0 ? `M = ${M}` : "M unavailable"}
          />
          <Metric
            label="Claim → candidate"
            value={offset === null ? "—" : `${offset >= 0 ? "+" : ""}${offset.toFixed(1)} s`}
            sub="start-time offset"
          />
          <Metric
            label="Null method"
            value={match?.null_method ?? "—"}
            sub={match?.searched ? `${match.n_lags_tested} lags` : "search not run"}
          />
        </div>
      </div>

      <div className="mt-4 grid grid-cols-1 gap-3 lg:grid-cols-2">
        <IntervalBlock
          label="Candidate interval"
          interval={candidate}
          uncertaintyMs={uncertainty}
          status={status}
          testId="candidate-interval"
          note="Estimated recording window on the reference clock."
        />
        <IntervalBlock
          label="Claimed interval"
          interval={claimed}
          uncertaintyMs={uncertainty}
          status={status}
          testId="claimed-interval"
          note="As supplied by the submitter; the uncertainty above belongs to the candidate estimate."
        />
      </div>

      {match?.p_value_unavailable_reason && (
        <p className="mt-3 rounded border border-warn/40 bg-warn/10 px-3 py-2 text-xs text-warn">
          p-value unavailable: {match.p_value_unavailable_reason}
        </p>
      )}

      {codes.length > 0 && (
        <div className="mt-4 flex flex-wrap gap-1.5" data-testid="reason-chips">
          {codes.map((code) => (
            <span
              key={code}
              data-testid="reason-chip"
              title={code}
              className="cursor-help rounded-full border border-border bg-panel-2 px-2.5 py-1 text-[11px] text-muted transition-colors hover:border-accent hover:text-text"
            >
              {reasonLabels[code][lang]}
            </span>
          ))}
        </div>
      )}
    </Card>
  );
}
