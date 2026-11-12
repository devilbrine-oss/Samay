"use client";
import dynamic from "next/dynamic";
import { useEffect, useRef, type CSSProperties } from "react";
import type { PlotDatum, PlotLayout } from "react-plotly.js/factory";

const Plot = dynamic(
  async () => {
    const createPlotlyComponent = (await import("react-plotly.js/factory")).default;
    const Plotly = (await import("plotly.js-cartesian-dist-min")).default;
    return createPlotlyComponent(Plotly);
  },
  { ssr: false, loading: () => <div className="h-64 animate-pulse rounded bg-panel-2" /> },
);

const DEFAULT_LAYOUT: PlotLayout = {
  paper_bgcolor: "rgba(0,0,0,0)",
  plot_bgcolor: "rgba(0,0,0,0)",
  font: { color: "#8DA2C0", family: "ui-sans-serif, system-ui" },
  margin: { l: 56, r: 16, t: 24, b: 40 },
  xaxis: { gridcolor: "#23324D", zerolinecolor: "#23324D" },
  yaxis: { gridcolor: "#23324D", zerolinecolor: "#23324D" },
  showlegend: true,
  legend: { orientation: "h" },
};

export function PlotlyChart({
  data,
  layout,
  height = 320,
  testId = "plotly-chart",
  onGraphDiv,
}: {
  data: ReadonlyArray<PlotDatum>;
  layout?: PlotLayout;
  height?: number;
  testId?: string;
  onGraphDiv?: (div: HTMLElement | null) => void;
}): JSX.Element {
  const cb = useRef(onGraphDiv);
  cb.current = onGraphDiv;

  useEffect(() => () => cb.current?.(null), []);

  const merged: PlotLayout = {
    ...DEFAULT_LAYOUT,
    ...layout,
    xaxis: { ...(DEFAULT_LAYOUT.xaxis as object), ...(layout?.xaxis as object ?? {}) },
    yaxis: { ...(DEFAULT_LAYOUT.yaxis as object), ...(layout?.yaxis as object ?? {}) },
  };
  const style: CSSProperties = { width: "100%", height };

  return (
    <div data-testid={testId} className="min-w-0">
      <Plot
        data={data}
        layout={merged}
        style={style}
        useResizeHandler
        config={{ displaylogo: false, responsive: true }}
        onInitialized={(_figure, gd) => cb.current?.(gd)}
        onUpdate={(_figure, gd) => cb.current?.(gd)}
      />
    </div>
  );
}
