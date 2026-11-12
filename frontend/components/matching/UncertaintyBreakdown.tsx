import type { DataKind } from "@/lib/schemas";
import { Card } from "@/components/Card";
import { DataKindBadge } from "@/components/DataKindBadge";
import { fmtNullable } from "@/lib/format";
import { rss, VIZ } from "@/lib/viz";

const ORDER = [
  "grid_resolution",
  "peak_half_width",
  "reference_clock",
  "audio_clock",
  "analysis_window",
] as const;

const LABELS: Record<string, string> = {
  grid_resolution: "Grid resolution",
  peak_half_width: "Peak half-width",
  reference_clock: "Reference clock",
  audio_clock: "Audio clock",
  analysis_window: "Analysis window",
};

export function UncertaintyBreakdown({
  components, totalMs, status, kind,
}: {
  components: Record<string, number>;
  totalMs: number | null;
  status: "uncalibrated" | "calibrated";
  kind: DataKind;
}): JSX.Element {
  const known = ORDER.filter((k) => typeof components[k] === "number");
  const extras = Object.keys(components)
    .filter((k) => !ORDER.includes(k as (typeof ORDER)[number]) && typeof components[k] === "number")
    .sort();
  const keys = [...known, ...extras];
  const values = keys.map((k) => components[k]);
  const max = values.length > 0 ? Math.max(...values) : 0;
  const computed = rss(values);
  const total = totalMs ?? (values.length > 0 ? computed : null);

  return (
    <Card
      title="Uncertainty breakdown"
      accent="warn"
      right={<DataKindBadge kind={kind} />}
    >
      <div data-testid="uncertainty-breakdown" className="space-y-2">
        {keys.length === 0 && (
          <p className="text-sm text-muted">No uncertainty components were reported for this run.</p>
        )}
        {keys.map((k) => {
          const v = components[k];
          const pct = max > 0 ? Math.max(2, (v / max) * 100) : 0;
          return (
            <div key={k} className="flex items-center gap-3 text-xs">
              <span className="w-32 shrink-0 truncate text-muted" title={k}>{LABELS[k] ?? k}</span>
              <div className="h-2.5 flex-1 overflow-hidden rounded bg-panel-2">
                <div
                  className="h-full rounded transition-all"
                  style={{ width: `${pct}%`, background: `linear-gradient(90deg, ${VIZ.amber}, ${VIZ.cyan})` }}
                />
              </div>
              <span className="w-20 text-right font-mono tabular-nums text-text">{fmtNullable(v, 1)} ms</span>
            </div>
          );
        })}

        <div className="mt-3 flex items-center justify-between border-t border-border pt-3">
          <span className="text-xs uppercase tracking-[0.12em] text-muted">Total (RSS)</span>
          <span data-testid="uncertainty-total" className="font-mono text-lg tabular-nums text-warn">
            ± {fmtNullable(total, 1)} ms
          </span>
        </div>
        {totalMs !== null && values.length > 0 && (
          <div className="text-right font-mono text-[10px] text-muted">
            component RSS = {fmtNullable(computed, 1)} ms
          </div>
        )}
        <p className="mt-2 text-[11px] font-semibold text-warn">
          uncertainty budget estimate — {status === "calibrated" ? "calibrated" : "uncalibrated"}
        </p>
      </div>
    </Card>
  );
}
