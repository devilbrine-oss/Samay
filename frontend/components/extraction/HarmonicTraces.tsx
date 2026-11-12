"use client";
import { useMemo, useState } from "react";
import type { PlotDatum, PlotLayout } from "react-plotly.js/factory";
import type { ExtractionResult, TraceModel } from "@/lib/schemas";
import { Card } from "@/components/Card";
import { DataKindBadge } from "@/components/DataKindBadge";
import { EmptyState } from "@/components/EmptyState";
import { PlotlyChart } from "@/components/PlotlyChart";
import { alpha, HARMONIC_COLOURS, runs, VIZ } from "@/lib/viz";

type YMode = "hz" | "dev";

function values(trace: TraceModel, mode: YMode): (number | null)[] {
  return trace.freq_hz.map((f) => (f === null ? null : mode === "dev" ? (f - 50) * 1000 : f));
}

function scatter(
  name: string,
  trace: TraceModel,
  mode: YMode,
  colour: string,
  width: number,
  visible: boolean,
): PlotDatum {
  const customdata = trace.t_s.map((_, i) => [
    trace.snr_db?.[i] ?? null,
    trace.quality[i] ?? null,
  ]);
  const unit = mode === "dev" ? "mHz" : "Hz";
  return {
    type: "scattergl",
    mode: "lines",
    name,
    x: trace.t_s,
    y: values(trace, mode),
    customdata,
    visible: visible ? true : "legendonly",
    connectgaps: false,
    line: { color: colour, width },
    hovertemplate:
      `t=%{x:.2f} s<br>` +
      `%{fullData.name}: %{y:.4f} ${unit}<br>` +
      `SNR=%{customdata[0]:.1f} dB<br>` +
      `quality=%{customdata[1]:.2f}<extra></extra>`,
  };
}

export function HarmonicTraces({ extraction }: { extraction: ExtractionResult }): JSX.Element {
  const [mode, setMode] = useState<YMode>("hz");
  const [highlightWeak, setHighlightWeak] = useState(true);
  const [visible, setVisible] = useState<Record<string, boolean>>({});

  const harmonics = useMemo(
    () =>
      Object.entries(extraction.harmonic_traces)
        .map(([key, trace]) => ({ key, k: Number(key), trace }))
        .filter((h) => Number.isFinite(h.k))
        .sort((a, b) => a.k - b.k),
    [extraction.harmonic_traces],
  );
  const fused = extraction.fused;
  const reference = fused ?? harmonics[0]?.trace ?? null;

  const isOn = (key: string): boolean => visible[key] !== false;
  const toggle = (key: string): void =>
    setVisible((v) => ({ ...v, [key]: v[key] === false }));

  const data: PlotDatum[] = [];
  for (const h of harmonics) {
    data.push(
      scatter(
        `k=${h.k}`,
        h.trace,
        mode,
        HARMONIC_COLOURS[h.k] ?? VIZ.violet,
        1.6,
        isOn(h.key),
      ),
    );
  }
  if (fused) {
    data.push(scatter("fused", fused, mode, VIZ.ink, 3.4, isOn("fused")));
  }

  const shapes: PlotLayout[] = [];
  if (highlightWeak && reference) {
    const t = reference.t_s;
    const step = reference.step_s;
    const mask = t.map((_, i) => {
      const q = reference.quality[i];
      const disagree = extraction.disagreement_mask?.[i] ?? false;
      return (q !== null && q < 0.3) || disagree;
    });
    for (const run of runs(mask)) {
      shapes.push({
        type: "rect",
        xref: "x",
        yref: "paper",
        x0: t[run.start] - step / 2,
        x1: t[run.end] + step / 2,
        y0: 0,
        y1: 1,
        fillcolor: alpha(VIZ.amber, 0.13),
        line: { width: 0 },
        layer: "below",
      });
    }
  }

  const xRange =
    reference && reference.t_s.length > 0
      ? [reference.t_s[0] - reference.step_s / 2, reference.t_s[reference.t_s.length - 1] + reference.step_s / 2]
      : undefined;

  if (data.length === 0) {
    return (
      <Card title="Harmonic traces" right={<DataKindBadge kind={extraction.audio.data_kind} />}>
        <EmptyState title="No harmonic traces available." />
      </Card>
    );
  }

  return (
    <Card
      title="Harmonic traces — fundamental-equivalent"
      accent="accent"
      right={<DataKindBadge kind={extraction.audio.data_kind} />}
    >
      <div className="mb-3 flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-muted">
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={mode === "dev"}
            onChange={(e) => setMode(e.target.checked ? "dev" : "hz")}
            className="h-4 w-4 accent-accent focus-ring"
          />
          Deviation from 50 Hz (mHz)
        </label>
        <label className="flex items-center gap-2">
          <input
            type="checkbox"
            checked={highlightWeak}
            onChange={(e) => setHighlightWeak(e.target.checked)}
            className="h-4 w-4 accent-accent focus-ring"
          />
          Highlight weak/disagreeing windows
        </label>
        <span className="ml-auto flex flex-wrap items-center gap-2" role="group" aria-label="Enable or disable harmonic view">
          {harmonics.map((h) => (
            <button
              key={h.key}
              type="button"
              aria-pressed={isOn(h.key)}
              onClick={() => toggle(h.key)}
              className={`rounded-full border px-2 py-0.5 font-mono transition-colors focus-ring ${
                isOn(h.key) ? "border-current" : "border-border opacity-45"
              }`}
              style={{ color: HARMONIC_COLOURS[h.k] ?? VIZ.violet }}
            >
              k={h.k}
            </button>
          ))}
          {fused && (
            <button
              type="button"
              aria-pressed={isOn("fused")}
              onClick={() => toggle("fused")}
              className={`rounded-full border border-border px-2 py-0.5 font-mono text-text transition-colors focus-ring ${
                isOn("fused") ? "" : "opacity-45"
              }`}
            >
              fused
            </button>
          )}
        </span>
      </div>

      <PlotlyChart
        testId="harmonic-traces"
        height={360}
        data={data}
        layout={{
          xaxis: { title: "Time from audio start (s)", range: xRange },
          yaxis: { title: mode === "dev" ? "Deviation (mHz)" : "Fundamental-equivalent frequency (Hz)" },
          shapes,
          hovermode: "x unified",
          legend: { orientation: "h", y: -0.22 },
        }}
      />
      <p className="mt-2 text-[11px] text-muted">
        Invalid windows are breaks in the line, never interpolated. Shaded bands mark quality &lt; 0.3 or
        harmonic disagreement.
      </p>
    </Card>
  );
}
