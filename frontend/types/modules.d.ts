// Minimal, strict typings for the offline Plotly bundle + factory.
declare module "plotly.js-cartesian-dist-min" {
  export interface ToImageOptions {
    format?: "png" | "svg" | "jpeg" | "webp";
    width?: number;
    height?: number;
    scale?: number;
  }
  export interface PlotlyStatic {
    toImage(gd: HTMLElement, opts?: ToImageOptions): Promise<string>;
    purge(gd: HTMLElement): void;
  }
  const Plotly: PlotlyStatic;
  export default Plotly;
}

declare module "react-plotly.js/factory" {
  import type { ComponentType, CSSProperties } from "react";

  export type PlotDatum = Record<string, unknown>;
  export type PlotLayout = Record<string, unknown>;
  export type PlotConfig = Record<string, unknown>;

  export interface PlotParams {
    data: ReadonlyArray<PlotDatum>;
    layout?: PlotLayout;
    config?: PlotConfig;
    style?: CSSProperties;
    className?: string;
    revision?: number;
    useResizeHandler?: boolean;
    onInitialized?: (figure: unknown, graphDiv: HTMLElement) => void;
    onUpdate?: (figure: unknown, graphDiv: HTMLElement) => void;
  }

  function createPlotlyComponent(plotly: object): ComponentType<PlotParams>;
  export default createPlotlyComponent;
}
