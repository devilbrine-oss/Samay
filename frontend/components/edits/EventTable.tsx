"use client";
import { useState } from "react";
import type { DataKind, EditResult } from "@/lib/schemas";
import { Card } from "@/components/Card";
import { DataKindBadge } from "@/components/DataKindBadge";
import { EmptyState } from "@/components/EmptyState";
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

export function EventTable({ edits, kind }: { edits: EditResult; kind: DataKind }): JSX.Element {
  const [review, setReview] = useState<Record<string, LocalStatus>>(() =>
    Object.fromEntries(edits.events.map((e) => [e.event_id, toLocal(e.review_status)])),
  );
  const [expanded, setExpanded] = useState<string | null>(null);

  return (
    <div className="space-y-3">
      {!edits.detector_validated && (
        <div
          data-testid="provisional-chip"
          className="inline-flex items-center gap-2 rounded-full border border-warn/60 warn-striped px-3 py-1.5 text-xs font-semibold text-warn"
        >
          <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-warn animate-pulseDot" />
          {PROVISIONAL_NOTE}
        </div>
      )}

      <Card title="Flagged events" accent="warn" right={<DataKindBadge kind={kind} />}>
        {edits.events.length === 0 ? (
          <EmptyState title={NO_EVENTS_NOTE} />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm" data-testid="event-table">
              <thead>
                <tr className="text-left text-[10px] uppercase tracking-[0.12em] text-muted">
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
                  return (
                    <>
                      <tr key={ev.event_id} data-testid="event-row" className="align-top hover:bg-panel-2/50">
                        <td className="py-2 pr-3 font-mono text-xs text-accent">{ev.event_id}</td>
                        <td className="py-2 pr-3 font-mono text-xs tabular-nums">
                          {ev.time_start_s.toFixed(1)}–{ev.time_end_s.toFixed(1)}
                          <div className="text-[10px] text-muted">
                            {fmtDuration(ev.time_start_s)} – {fmtDuration(ev.time_end_s)}
                          </div>
                        </td>
                        <td className="py-2 pr-3">
                          <span className="flex flex-wrap gap-1">
                            {ev.detectors.map((d) => (
                              <span
                                key={d}
                                className="rounded-full border px-1.5 py-0.5 text-[10px]"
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
                            onClick={() => setExpanded(open ? null : ev.event_id)}
                            aria-expanded={open}
                            className="rounded border border-border px-2 py-0.5 text-[11px] text-muted hover:text-text focus-ring"
                          >
                            {open ? "Hide" : `Show (${featureEntries.length})`}
                          </button>
                        </td>
                        <td className="py-2">
                          <label className="sr-only" htmlFor={`review-${ev.event_id}`}>
                            Review status for {ev.event_id}
                          </label>
                          <select
                            id={`review-${ev.event_id}`}
                            data-testid="review-select"
                            value={review[ev.event_id] ?? "candidate"}
                            onChange={(e) =>
                              setReview((r) => ({ ...r, [ev.event_id]: e.target.value as LocalStatus }))
                            }
                            className="rounded border border-border bg-panel-2 px-2 py-1 text-xs text-text focus-ring"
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
                            <div className="rounded border border-border bg-panel-2/60 p-2">
                              {featureEntries.length === 0 ? (
                                <span className="text-xs text-muted">No features reported.</span>
                              ) : (
                                <dl className="grid grid-cols-2 gap-1 text-[11px] sm:grid-cols-4">
                                  {featureEntries.map(([k, v]) => (
                                    <div key={k} className="flex justify-between gap-2 rounded bg-panel px-2 py-1">
                                      <dt className="truncate text-muted" title={k}>{k}</dt>
                                      <dd className="font-mono tabular-nums">{fmtNullable(v, 3)}</dd>
                                    </div>
                                  ))}
                                </dl>
                              )}
                              <p className="mt-2 text-[11px] text-muted">{ev.note}</p>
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
        )}

        <p className="mt-3 rounded border border-warn/40 bg-warn/10 px-3 py-2 text-xs font-semibold text-warn">
          {STANDING_NOTE}
        </p>
      </Card>

      <Card title="Time-scale estimate" right={<DataKindBadge kind={kind} />}>
        <div className="flex flex-wrap items-baseline gap-3">
          <span className="font-mono text-2xl tabular-nums text-text">
            {fmtNullable(edits.time_scale_estimate, 5)}
          </span>
          <span className="font-mono text-sm text-muted">± {fmtNullable(edits.time_scale_sigma, 5)}</span>
          <span className="rounded-full border border-border px-2 py-0.5 text-[11px] text-muted">
            false-alarm rate / min: {fmtNullable(edits.false_alarm_rate_per_min, 3)}
          </span>
          <span className={`rounded-full border px-2 py-0.5 text-[11px] ${
            edits.detector_validated ? "border-ok/50 text-ok" : "border-warn/50 text-warn"
          }`}>
            detector {edits.detector_validated ? "validated" : "not validated"}
          </span>
        </div>
        <p className="mt-2 text-[11px] leading-snug text-muted">{TIME_SCALE_NOTE}</p>
      </Card>
    </div>
  );
}
