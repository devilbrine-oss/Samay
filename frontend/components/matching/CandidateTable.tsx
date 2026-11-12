"use client";
import type { DataKind, MatchResult } from "@/lib/schemas";
import { Card } from "@/components/Card";
import { DataKindBadge } from "@/components/DataKindBadge";
import { EmptyState } from "@/components/EmptyState";
import { fmtNullable, formatUtc } from "@/lib/format";

export function CandidateTable({
  match, kind, selectedLagS, onSelect,
}: {
  match: MatchResult;
  kind: DataKind;
  selectedLagS: number | null;
  onSelect: (lagS: number) => void;
}): JSX.Element {
  return (
    <Card
      title="Candidates"
      accent="warn"
      right={<DataKindBadge kind={kind} />}
    >
      {match.candidates.length === 0 ? (
        <EmptyState title="No distinct peaks.">
          The search found no candidate lags above the peak-selection rules.
        </EmptyState>
      ) : (
        <>
          <p className="mb-2 text-[11px] text-muted">
            Select a candidate to re-align the overlay at that lag.
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-sm" data-testid="candidate-table">
              <thead>
                <tr className="text-left text-[10px] uppercase tracking-[0.12em] text-muted">
                  <th className="py-2 pr-3">Rank</th>
                  <th className="py-2 pr-3">Start (UTC)</th>
                  <th className="py-2 pr-3 text-right">Lag (s)</th>
                  <th className="py-2 pr-3 text-right">ρ</th>
                  <th className="py-2 pr-3 text-right">Overlap</th>
                  <th className="py-2 pr-3 text-right">Valid</th>
                  <th className="py-2 text-right">p</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {match.candidates.map((c) => {
                  const active = selectedLagS === c.lag_s;
                  return (
                    <tr
                      key={`${c.rank}-${c.lag_s}`}
                      data-testid="candidate-row"
                      data-selected={active ? "true" : "false"}
                      tabIndex={0}
                      aria-current={active ? "true" : undefined}
                      onClick={() => onSelect(c.lag_s)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter" || e.key === " ") {
                          e.preventDefault();
                          onSelect(c.lag_s);
                        }
                      }}
                      className={`cursor-pointer transition-colors focus-ring ${
                        active ? "bg-accent/10 text-text" : "hover:bg-panel-2/60"
                      }`}
                    >
                      <td className="py-2 pr-3">
                        <span className={`inline-flex h-5 w-5 items-center justify-center rounded font-mono text-xs ${
                          active ? "bg-accent text-bg" : "bg-panel-2 text-muted"
                        }`}>
                          {c.rank}
                        </span>
                      </td>
                      <td className="py-2 pr-3 font-mono text-[11px] tabular-nums text-muted">{formatUtc(c.start_utc)}</td>
                      <td className="py-2 pr-3 text-right font-mono tabular-nums">{c.lag_s.toFixed(1)}</td>
                      <td className="py-2 pr-3 text-right font-mono tabular-nums text-accent">{fmtNullable(c.correlation, 4)}</td>
                      <td className="py-2 pr-3 text-right font-mono tabular-nums">{c.overlap_count}</td>
                      <td className="py-2 pr-3 text-right font-mono tabular-nums">{(c.valid_fraction * 100).toFixed(1)}%</td>
                      <td className="py-2 text-right font-mono tabular-nums">
                        {c.rank === 1 ? fmtNullable(c.p_value, 6) : "—"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </>
      )}
    </Card>
  );
}
