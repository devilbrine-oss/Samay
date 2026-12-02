"use client";
import dynamic from "next/dynamic";
import { useEffect, useRef, useState, type CSSProperties } from "react";
import type { PlotDatum, PlotLayout } from "react-plotly.js/factory";
import { VIZ } from "@/lib/viz";

const Plot = dynamic(
  async () => {
    const createPlotlyComponent = (await import("react-plotly.js/factory")).default;
    const Plotly = (await import("plotly.js-cartesian-dist-min")).default;
    return createPlotlyComponent(Plotly);
  },
  { ssr: false },
);

const AXIS = {
  gridcolor: VIZ.grid,
  zerolinecolor: VIZ.zero,
  linecolor: VIZ.grid,
  tickcolor: VIZ.grid,
  tickfont: { size: 12, color: VIZ.muted },
  titlefont: { size: 12, color: VIZ.muted },
};

const DEFAULT_LAYOUT: PlotLayout = {
  paper_bgcolor: "rgba(0,0,0,0)",
  plot_bgcolor: "rgba(0,0,0,0)",
  font: { color: VIZ.muted, size: 12 },
  // Legend sits below the plotting area so it can never cover the data.
  margin: { l: 56, r: 18, t: 24, b: 64 },
  xaxis: AXIS,
  yaxis: AXIS,
  showlegend: true,
  legend: {
    orientation: "h",
    x: 0,
    xanchor: "left",
    y: -0.22,
    yanchor: "top",
    font: { size: 12, color: VIZ.muted },
    bgcolor: "rgba(0,0,0,0)",
  },
};

export function PlotlyChart({
  data,
  layout,
  height,
  testId = "plotly-chart",
  onGraphDiv,
}: {
  data: ReadonlyArray<PlotDatum>;
  layout?: PlotLayout;
  /** Omit for the standard 320px desktop / 240px phone chart. */
  height?: number;
  testId?: string;
  onGraphDiv?: (div: HTMLElement | null) => void;
}): JSX.Element {
  const cb = useRef(onGraphDiv);
  cb.current = onGraphDiv;
  const [ready, setReady] = useState(false);

  useEffect(() => () => cb.current?.(null), []);

  const merged: PlotLayout = {
    ...DEFAULT_LAYOUT,
    ...layout,
    legend: { ...(DEFAULT_LAYOUT.legend as object), ...(layout?.legend as object ?? {}) },
    xaxis: { ...AXIS, ...(layout?.xaxis as object ?? {}) },
    yaxis: { ...AXIS, ...(layout?.yaxis as object ?? {}) },
  };
  const style: CSSProperties = { width: "100%", height: "100%" };
  const sizeClass = height ? undefined : "h-[240px] sm:h-[320px]";

  return (
    <div
      data-testid={testId}
      className={`relative min-w-0 ${sizeClass ?? ""}`}
      style={height ? { height } : undefined}
    >
      <Plot
        data={data}
        layout={merged}
        style={style}
        useResizeHandler
        config={{
          displaylogo: false,
          responsive: true,
          scrollZoom: true,
          // Modebar stays in ink: muted by default, ink blue when active.
          modebar: { bgcolor: "rgba(0,0,0,0)", color: VIZ.muted, activecolor: VIZ.cyan },
        }}
        onInitialized={(_figure, gd) => { setReady(true); cb.current?.(gd); }}
        onUpdate={(_figure, gd) => cb.current?.(gd)}
      />
      {!ready && (
        <div className="absolute inset-0 animate-pulse rounded bg-panel-2" aria-hidden data-testid={`${testId}-loading`} />
      )}
    </div>
  );
}
