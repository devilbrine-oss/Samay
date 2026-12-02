"use client";
import { useEffect, useRef, useState } from "react";
import type { DataKind, EditResult } from "@/lib/schemas";
import { Card } from "@/components/Card";
import { DataKindBadge } from "@/components/DataKindBadge";
import { EmptyState } from "@/components/EmptyState";
import { useT } from "@/lib/i18n";
import { fmtDuration, fmtNullable } from "@/lib/format";
import { DETECTOR_COLOURS, VIZ } from "@/lib/viz";

export const STANDING_NOTE = "Suspicious signal discontinuity; not proof of deliberate editing.";
export const PROVISIONAL_NOTE = "Thresholds provisional — false-alarm rate not yet measured";
export const NO_EVENTS_NOTE = "No flagged discontinuities. This does not prove the recording is unedited.";
export const TIME_SCALE_NOTE =
  "The time-scale estimate reflects gradual speed drift. Its sensitivity is limited on short or low-SNR recordings, and it does not localise an edit.";

type LocalStatus = "candidate" | "confirmed" | "rejected";

const CLASS_LABEL: Record<string, string> = {
  cut_or_splice: "cut / splice",
  insertion: "insertion",
  speed_change: "speed change",
  unknown: "unknown",
};

function toLocal(status: string): LocalStatus {
  if (status === "reviewed_confirmed") return "confirmed";
  if (status === "reviewed_rejected") return "rejected";
  return "candidate";
}

const OPTIONS: Array<{ value: LocalStatus; key: "edits.review.needs" | "edits.review.agrees" | "edits.review.dismisses" }> = [
  { value: "candidate", key: "edits.review.needs" },
  { value: "confirmed", key: "edits.review.agrees" },
  { value: "rejected", key: "edits.review.dismisses" },
];

export function EventTable({
  edits, kind, selectedId = null, onSelect,
}: {
  edits: EditResult;
  kind: DataKind;
  selectedId?: string | null;
  onSelect?: (id: string) => void;
}): JSX.Element {
  const { t } = useT();
  const [review, setReview] = useState<Record<string, LocalStatus>>(() =>
    Object.fromEntries(edits.events.map((e) => [e.event_id, toLocal(e.review_status)])),
  );
  const [expanded, setExpanded] = useState<string | null>(null);
  const rows = useRef<Record<string, HTMLTableRowElement | null>>({});

  // The timeline and CUSUM plots drive the selection; keep the matching row in
  // view so the reader never has to hunt for it.
  useEffect(() => {
    if (!selectedId) return;
    const el = rows.current[selectedId];
    if (el && typeof el.scrollIntoView === "function") el.scrollIntoView({ block: "nearest" });
  }, [selectedId]);

  return (
    <div className="space-y-3">
      {!edits.detector_validated && (
        <div
          data-testid="provisional-chip"
          className="inline-flex items-center rounded-full border border-warn bg-warn-soft warn-striped px-3 py-1.5 text-xs font-semibold text-warn"
        >
          {PROVISIONAL_NOTE}
        </div>
      )}

      <Card title="Flagged events" accent="warn" right={<DataKindBadge kind={kind} />}>
        {edits.events.length === 0 ? (
          <EmptyState title={NO_EVENTS_NOTE} />
        ) : (
          <>
            {/* Phone stacked cards */}
            <ul className="space-y-2 sm:hidden">
              {edits.events.map((ev) => {
                const active = ev.event_id === selectedId;
                const current = review[ev.event_id] ?? "candidate";
                return (
                  <li
                    key={`card-${ev.event_id}`}
                    onClick={() => onSelect?.(ev.event_id)}
                    className={`space-y-2 rounded-lg border border-border p-3 text-sm transition-colors ${
                      active ? "bg-accent-soft" : "bg-panel hover:bg-panel-2"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-semibold text-accent">{ev.event_id}</span>
                      <span className="font-mono text-xs text-text">Score {fmtNullable(ev.score, 2)}</span>
                    </div>
                    <div className="font-mono text-xs text-muted">
                      {ev.time_start_s.toFixed(1)}–{ev.time_end_s.toFixed(1)} s ({fmtDuration(ev.time_start_s)} – {fmtDuration(ev.time_end_s)}) · {CLASS_LABEL[ev.class_hint] ?? ev.class_hint}
                    </div>
                    <div className="flex flex-wrap gap-1">
                      {ev.detectors.map((d) => (
                        <span
                          key={d}
                          className="rounded-full border px-2 py-0.5 text-xs"
                          style={{
                            color: DETECTOR_COLOURS[d] ?? VIZ.muted,
                            borderColor: DETECTOR_COLOURS[d] ?? VIZ.grid,
                          }}
                        >
                          {d}
                        </span>
                      ))}
                    </div>
                    <div
                      role="group"
                      aria-label={`Review status for ${ev.event_id}`}
                      className="inline-flex w-full overflow-hidden rounded border border-input"
                    >
                      {OPTIONS.map((o) => (
                        <button
                          key={o.value}
                          type="button"
                          aria-pressed={current === o.value}
                          onClick={(e) => {
                            e.stopPropagation();
                            setReview((r) => ({ ...r, [ev.event_id]: o.value }));
                          }}
                          className={`min-h-[40px] flex-1 px-2 text-xs font-medium transition-colors focus-ring ${
                            current === o.value ? "bg-accent text-bg" : "text-muted hover:text-text"
                          }`}
                        >
                          {t(o.key)}
                        </button>
                      ))}
                    </div>
                  </li>
                );
              })}
            </ul>

            {/* Tablet / desktop table */}
            <div className="hidden overflow-x-auto sm:block">
              <table className="w-full text-sm" data-testid="event-table">
              <thead>
                <tr className="text-left text-xs uppercase tracking-[0.12em] text-muted">
                  <th className="py-2 pr-3">ID</th>
                  <th className="py-2 pr-3">Time (s)</th>
                  <th className="py-2 pr-3">Detectors</th>
                  <th className="py-2 pr-3 text-right">Score</th>
                  <th className="py-2 pr-3">Class hint</th>
                  <th className="py-2 pr-3">Features</th>
                  <th className="py-2">
                    Review
                    <span className="ml-1 font-normal normal-case text-warn">(local, not saved)</span>
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {edits.events.map((ev) => {
                  const open = expanded === ev.event_id;
                  const featureEntries = Object.entries(ev.features);
                  const active = ev.event_id === selectedId;
                  const current = review[ev.event_id] ?? "candidate";
                  return (
                    <>
                      <tr
                        key={ev.event_id}
                        ref={(el) => { rows.current[ev.event_id] = el; }}
                        data-testid="event-row"
                        data-selected={active ? "true" : "false"}
                        onClick={() => onSelect?.(ev.event_id)}
                        className={`align-top transition-colors ${active ? "bg-accent-soft" : "hover:bg-panel-2"}`}
                      >
                        <td className="py-2 pr-3 font-mono text-xs text-accent">{ev.event_id}</td>
                        <td className="py-2 pr-3 font-mono text-xs tabular-nums">
                          {ev.time_start_s.toFixed(1)}–{ev.time_end_s.toFixed(1)}
                          <div className="text-xs text-muted">
                            {fmtDuration(ev.time_start_s)} – {fmtDuration(ev.time_end_s)}
                          </div>
                        </td>
                        <td className="py-2 pr-3">
                          <span className="flex flex-wrap gap-1">
                            {ev.detectors.map((d) => (
                              <span
                                key={d}
                                className="rounded-full border px-1.5 py-0.5 text-xs"
                                style={{
                                  color: DETECTOR_COLOURS[d] ?? VIZ.muted,
                                  borderColor: DETECTOR_COLOURS[d] ?? VIZ.grid,
                                }}
                              >
                                {d}
                              </span>
                            ))}
                          </span>
                        </td>
                        <td className="py-2 pr-3 text-right font-mono tabular-nums">{fmtNullable(ev.score, 2)}</td>
                        <td className="py-2 pr-3 text-xs">{CLASS_LABEL[ev.class_hint] ?? ev.class_hint}</td>
                        <td className="py-2 pr-3">
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              setExpanded(open ? null : ev.event_id);
                            }}
                            aria-expanded={open}
                            className="min-h-[32px] rounded border border-border px-2 py-0.5 text-xs text-muted hover:text-text focus-ring"
                          >
                            {open ? "Hide" : `Show (${featureEntries.length})`}
                          </button>
                        </td>
                        <td className="py-2">
                          <div
                            role="group"
                            aria-label={`Review status for ${ev.event_id}`}
                            className="inline-flex overflow-hidden rounded border border-input"
                          >
                            {OPTIONS.map((o) => (
                              <button
                                key={o.value}
                                type="button"
                                data-testid={`review-${o.value}`}
                                aria-pressed={current === o.value}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  setReview((r) => ({ ...r, [ev.event_id]: o.value }));
                                }}
                                className={`min-h-[40px] px-2.5 text-xs transition-colors focus-ring ${
                                  current === o.value
                                    ? o.value === "confirmed"
                                      ? "bg-ok-soft font-semibold text-ok"
                                      : o.value === "rejected"
                                        ? "bg-bad-soft font-semibold text-bad"
                                        : "bg-panel-2 font-semibold text-text"
                                    : "text-muted hover:text-text"
                                }`}
                              >
                                {t(o.key)}
                              </button>
                            ))}
                          </div>
                          {/* Mirror of the visible control for form-based automation. */}
                          <select
                            data-testid="review-select"
                            hidden
                            value={current}
                            onChange={(e) =>
                              setReview((r) => ({ ...r, [ev.event_id]: e.target.value as LocalStatus }))
                            }
                          >
                            <option value="candidate">candidate</option>
                            <option value="confirmed">confirmed</option>
                            <option value="rejected">rejected</option>
                          </select>
                        </td>
                      </tr>
                      {open && (
                        <tr key={`${ev.event_id}-features`}>
                          <td colSpan={7} className="pb-3 pt-1">
                            <div className="rounded border border-border bg-panel-2 p-2">
                              {featureEntries.length === 0 ? (
                                <span className="text-xs text-muted">No features reported.</span>
                              ) : (
                                <dl className="grid grid-cols-2 gap-1 text-xs sm:grid-cols-4">
                                  {featureEntries.map(([k, v]) => (
                                    <div key={k} className="flex justify-between gap-2 rounded bg-panel px-2 py-1">
                                      <dt className="truncate text-muted" title={k}>{k}</dt>
                                      <dd className="font-mono tabular-nums">{fmtNullable(v, 3)}</dd>
                                    </div>
                                  ))}
                                </dl>
                              )}
                              <p className="mt-2 text-xs text-muted">{ev.note}</p>
                            </div>
                          </td>
                        </tr>
                      )}
                    </>
                  );
                })}
                </tbody>
              </table>
            </div>
          </>
        )}

        {edits.events.length > 0 && (
          <p className="mt-2 text-xs text-muted">{t("edits.review.note")}</p>
        )}

        <p className="mt-3 rounded border border-warn bg-warn-soft px-3 py-2 text-xs font-semibold text-warn">
          {STANDING_NOTE}
        </p>
      </Card>

      <Card title="Time-scale estimate" right={<DataKindBadge kind={kind} />}>
        <div className="flex flex-wrap items-baseline gap-3">
          <span className="font-mono text-2xl tabular-nums text-text">
            {fmtNullable(edits.time_scale_estimate, 5)}
          </span>
          <span className="font-mono text-sm text-muted">± {fmtNullable(edits.time_scale_sigma, 5)}</span>
          <span className="rounded-full border border-border px-2 py-0.5 text-xs text-muted">
            false-alarm rate / min: {fmtNullable(edits.false_alarm_rate_per_min, 3)}
          </span>
          <span className={`rounded-full border px-2 py-0.5 text-xs ${
            edits.detector_validated ? "border-ok text-ok" : "border-warn text-warn"
          }`}>
            detector {edits.detector_validated ? "validated" : "not validated"}
          </span>
        </div>
        <p className="mt-2 text-xs leading-snug text-muted">{TIME_SCALE_NOTE}</p>
      </Card>
    </div>
  );
}
