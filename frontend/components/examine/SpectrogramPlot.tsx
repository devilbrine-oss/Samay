"use client";
import { useEffect, useState } from "react";
import { getSpectrogram, tryGet, ApiError } from "@/lib/api";
import type { ExtractionResult, SpectrogramView } from "@/lib/schemas";
import { useT } from "@/lib/i18n";
import { Card } from "@/components/Card";
import { PlotlyChart } from "@/components/PlotlyChart";
import { DataKindBadge } from "@/components/DataKindBadge";
import { Skeleton } from "@/components/Skeleton";
import type { DataKind } from "@/lib/schemas";
import { VIZ } from "@/lib/viz";

const HARMONICS = [2, 3, 4] as const;

export function SpectrogramPlot({ id, extraction }: {
  id: string; extraction: ExtractionResult | null;
}): JSX.Element {
  const { t } = useT();
  const [harmonic, setHarmonic] = useState<number>(2);
  const [view, setView] = useState<SpectrogramView | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const ctrl = new AbortController();
    setView(null);
    tryGet(() => getSpectrogram(id, harmonic, ctrl.signal))
      .then((v) => { if (!ctrl.signal.aborted) setView(v); })
      .catch((e: unknown) => {
        if (!ctrl.signal.aborted) setError(e instanceof ApiError ? e.code : "error");
      });
    return () => ctrl.abort();
  }, [id, harmonic]);

  const centre = harmonic * 50;
  const data: Record<string, unknown>[] = [];
  if (view) {
    data.push({
      type: "heatmap", x: view.times_s, y: view.freqs_hz, z: view.mag_db,
      colorscale: "Viridis", colorbar: { title: "dB" },
    });
    const fused = extraction?.fused;
    if (fused) {
      data.push({
        type: "scatter", mode: "lines", name: `fused ×${harmonic}`,
        x: fused.t_s, y: fused.freq_hz.map((f) => (f === null ? null : f * harmonic)),
        line: { color: VIZ.cyan, width: 2 }, connectgaps: false,
      });
    }
  }

  return (
    <Card
      title={`${t("examine.harmonic")} ${harmonic} (${centre} Hz)`}
      right={view ? <DataKindBadge kind={view.data_kind as DataKind} /> : undefined}
    >
      <div role="group" aria-label={t("examine.harmonic.label")} className="mb-3 inline-flex overflow-hidden rounded border border-input text-sm">
        {HARMONICS.map((k) => (
          <button
            key={k} type="button" onClick={() => setHarmonic(k)} aria-pressed={harmonic === k}
            className={`min-h-[40px] px-3 font-medium transition-colors focus-ring ${harmonic === k ? "bg-accent text-bg" : "text-muted hover:text-text"}`}
          >
            {k * 50} Hz
          </button>
        ))}
      </div>
      {error && <div className="text-xs text-bad">{error}</div>}
      {!view && !error && <Skeleton className="h-64 w-full" />}
      {view && (
        <PlotlyChart
          testId="spectrogram"
          height={300}
          data={data}
          layout={{
            yaxis: { range: [centre - 2, centre + 2], title: "Hz" },
            xaxis: { title: "s" },
            shapes: [{
              type: "line", xref: "paper", x0: 0, x1: 1, y0: centre, y1: centre,
              line: { color: VIZ.amber, width: 1, dash: "dash" },
            }],
          }}
        />
      )}
    </Card>
  );
}
