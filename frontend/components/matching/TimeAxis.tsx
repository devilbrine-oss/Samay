"use client";
import { useT } from "@/lib/i18n";

type Interval = readonly [string, string] | null;

const NPT_OFFSET_MS = 345 * 60 * 1000;

/** HH:MM:SS on Nepal time, the clock an examiner in Kathmandu reads. */
function nptClock(ms: number): string {
  return new Date(ms + NPT_OFFSET_MS).toISOString().slice(11, 19);
}

/**
 * Claimed and candidate interval on one shared axis, so a reader can see
 * whether they overlap before reading a single number. The candidate's
 * uncertainty is drawn as whiskers at both edges.
 */
export function TimeAxis({ claimed, candidate, uncertaintyMs, offsetS }: {
  claimed: Interval;
  candidate: Interval;
  uncertaintyMs: number | null;
  offsetS: number | null;
}): JSX.Element | null {
  const { t } = useT();
  if (!claimed && !candidate) return null;

  const u = Math.max(0, uncertaintyMs ?? 0);
  const cStart = candidate ? Date.parse(candidate[0]) : Number.NaN;
  const cEnd = candidate ? Date.parse(candidate[1]) : Number.NaN;
  const kStart = claimed ? Date.parse(claimed[0]) : Number.NaN;
  const kEnd = claimed ? Date.parse(claimed[1]) : Number.NaN;

  const marks = [cStart - u, cEnd + u, kStart, kEnd].filter((n) => Number.isFinite(n));
  const lo = Math.min(...marks);
  const hi = Math.max(...marks);
  const pad = Math.max(1000, (hi - lo) * 0.06);
  const min = lo - pad;
  const span = Math.max(1, hi + pad - min);
  const pct = (ms: number): number => Math.max(0, Math.min(100, ((ms - min) / span) * 100));

  const overlap = Number.isFinite(cStart) && Number.isFinite(kStart) && cStart < kEnd && kStart < cEnd;

  const whiskers = Number.isFinite(cStart) && u > 0 ? [cStart, cEnd] : [];

  return (
    <figure
      data-testid="time-axis"
      className="rounded-lg border border-border bg-panel-2 p-3"
      aria-label={[
        `${t("matching.axis.claimed")} ${Number.isFinite(kStart) ? nptClock(kStart) : "—"} – ${Number.isFinite(kEnd) ? nptClock(kEnd) : "—"} ${t("matching.npt")}`,
        `${t("matching.axis.candidate")} ${Number.isFinite(cStart) ? nptClock(cStart) : "—"} – ${Number.isFinite(cEnd) ? nptClock(cEnd) : "—"} ${t("matching.npt")}, ± ${Math.round(u)} ms`,
      ].join("; ")}
    >
      <div className="flex gap-3">
        <div className="w-20 shrink-0 pt-0.5 text-xs text-muted">
          <div className="flex h-[26px] items-center">{t("matching.axis.claimed")}</div>
          <div className="flex h-[26px] items-center">{t("matching.axis.candidate")}</div>
        </div>
        <div className="min-w-0 flex-1">
          <div className="relative h-[26px]">
            <div className="absolute inset-x-0 top-1/2 h-px -translate-y-1/2 bg-border" aria-hidden />
            {Number.isFinite(kStart) && (
              <div
                className="absolute top-1/2 h-2.5 -translate-y-1/2 rounded-sm bg-info"
                style={{ left: `${pct(kStart)}%`, width: `${Math.max(0.6, pct(kEnd) - pct(kStart))}%` }}
              />
            )}
          </div>

          <div className="relative h-[26px]">
            <div className="absolute inset-x-0 top-1/2 h-px -translate-y-1/2 bg-border" aria-hidden />
            {Number.isFinite(cStart) && (
              <div
                className="absolute top-1/2 h-2.5 -translate-y-1/2 rounded-sm bg-accent"
                style={{ left: `${pct(cStart)}%`, width: `${Math.max(0.6, pct(cEnd) - pct(cStart))}%` }}
              />
            )}
            {whiskers.map((center, i) => (
              <div key={i}>
                <div
                  className="absolute top-1/2 h-px -translate-y-1/2 bg-warn"
                  style={{ left: `${pct(center - u)}%`, width: `${Math.max(0.4, pct(center + u) - pct(center - u))}%` }}
                  aria-hidden
                />
                <div className="absolute top-1/2 h-3 w-px -translate-y-1/2 bg-warn" style={{ left: `${pct(center - u)}%` }} aria-hidden />
                <div className="absolute top-1/2 h-3 w-px -translate-y-1/2 bg-warn" style={{ left: `${pct(center + u)}%` }} aria-hidden />
              </div>
            ))}
          </div>

          <div className="mt-1 flex justify-between font-mono text-xs tabular-nums text-muted">
            <span>{nptClock(min)}</span>
            <span>{nptClock(min + span)}</span>
          </div>
        </div>
      </div>

      <figcaption className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
        <span>{overlap ? t("matching.axis.overlap") : t("matching.axis.separate")}</span>
        {offsetS !== null && (
          <span className="font-mono tabular-nums text-text">
            {t("matching.axis.offset")} {offsetS >= 0 ? "+" : ""}
            {offsetS.toFixed(1)} s
          </span>
        )}
      </figcaption>
    </figure>
  );
}
