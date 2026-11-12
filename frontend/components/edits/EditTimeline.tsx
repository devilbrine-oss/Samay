"use client";
import type { DataKind, EditEvent, EditResult } from "@/lib/schemas";
import { Card } from "@/components/Card";
import { DataKindBadge } from "@/components/DataKindBadge";
import { EmptyState } from "@/components/EmptyState";
import { fmtDuration } from "@/lib/format";
import { alpha, DETECTOR_COLOURS, VIZ } from "@/lib/viz";

export function EditTimeline({
  edits, durationS, selectedId, onSelect, kind,
}: {
  edits: EditResult;
  durationS: number;
  selectedId: string | null;
  onSelect: (id: string) => void;
  kind: DataKind;
}): JSX.Element {
  const span = durationS > 0 ? durationS : 1;
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => f * span);

  return (
    <Card title="Event timeline" accent="warn" right={<DataKindBadge kind={kind} />}>
      {edits.events.length === 0 ? (
        <EmptyState title="No flagged discontinuities. This does not prove the recording is unedited." />
      ) : (
        <div data-testid="edit-timeline">
          <div className="relative h-16 w-full overflow-hidden rounded-lg border border-border bg-panel-2/60">
            <div aria-hidden className="absolute inset-x-0 top-1/2 h-px bg-border" />
            {ticks.map((t, i) => (
              <div
                key={i}
                aria-hidden
                className="absolute top-0 h-full w-px bg-border/60"
                style={{ left: `${(t / span) * 100}%` }}
              />
            ))}
            {edits.events.map((ev: EditEvent) => {
              const left = Math.max(0, Math.min(100, (ev.time_start_s / span) * 100));
              const rawWidth = ((ev.time_end_s - ev.time_start_s) / span) * 100;
              const width = Math.max(0.8, Math.min(100 - left, rawWidth));
              const colour = DETECTOR_COLOURS[ev.detectors[0] ?? "cusum"] ?? VIZ.amber;
              const active = ev.event_id === selectedId;
              return (
                <button
                  key={ev.event_id}
                  type="button"
                  data-testid="timeline-event"
                  data-selected={active ? "true" : "false"}
                  onClick={() => onSelect(ev.event_id)}
                  aria-pressed={active}
                  title={`${ev.event_id} · ${ev.time_start_s.toFixed(1)}–${ev.time_end_s.toFixed(1)} s · ${ev.detectors.join(", ")}`}
                  className={`absolute top-2 bottom-2 rounded transition-all focus-ring ${
                    active ? "ring-2 ring-accent" : "hover:brightness-125"
                  }`}
                  style={{
                    left: `${left}%`,
                    width: `${width}%`,
                    minWidth: "10px",
                    background: alpha(colour, active ? 0.85 : 0.55),
                    borderLeft: `2px solid ${colour}`,
                  }}
                >
                  <span className="sr-only">{ev.event_id}</span>
                </button>
              );
            })}
          </div>
          <div className="mt-1 flex justify-between font-mono text-[10px] tabular-nums text-muted">
            {ticks.map((t, i) => <span key={i}>{fmtDuration(t)}</span>)}
          </div>
          <div className="mt-3 flex flex-wrap gap-2 text-[11px]">
            {Object.entries(DETECTOR_COLOURS).map(([name, colour]) => (
              <span key={name} className="inline-flex items-center gap-1.5 rounded-full border border-border px-2 py-0.5 text-muted">
                <span aria-hidden className="h-2 w-2 rounded-full" style={{ background: colour }} />
                {name}
              </span>
            ))}
          </div>
        </div>
      )}
    </Card>
  );
}
