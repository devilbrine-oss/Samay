"use client";
import { useEffect, useRef, useState } from "react";
import type WaveSurfer from "wavesurfer.js";
import { Card } from "@/components/Card";
import { fmtDuration } from "@/lib/format";
import { useT } from "@/lib/i18n";
import { VIZ } from "@/lib/viz";

export function WaveformPlayer({ src }: { src: string }): JSX.Element {
  const { t } = useT();
  const containerRef = useRef<HTMLDivElement>(null);
  const wsRef = useRef<WaveSurfer | null>(null);
  const [playing, setPlaying] = useState(false);
  const [time, setTime] = useState(0);
  const [duration, setDuration] = useState(0);
  const [zoom, setZoom] = useState(50);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let destroyed = false;
    let ws: WaveSurfer | null = null;
    const container = containerRef.current;
    if (!container) return;
    void (async () => {
      const WaveSurferCtor = (await import("wavesurfer.js")).default;
      if (destroyed || !containerRef.current) return;
      ws = WaveSurferCtor.create({
        container: containerRef.current,
        url: src,
        waveColor: VIZ.wave,
        progressColor: VIZ.cyan,
        cursorColor: VIZ.ink,
        height: 96,
        barWidth: 2,
        normalize: true,
      });
      wsRef.current = ws;
      ws.on("ready", () => { setDuration(ws?.getDuration() ?? 0); });
      ws.on("timeupdate", (t: number) => setTime(t));
      ws.on("play", () => setPlaying(true));
      ws.on("pause", () => setPlaying(false));
      ws.on("finish", () => setPlaying(false));
      ws.on("error", () => setError("Could not load audio"));
    })();
    return () => {
      destroyed = true;
      ws?.destroy();
      wsRef.current = null;
    };
  }, [src]);

  useEffect(() => {
    wsRef.current?.zoom(zoom);
  }, [zoom]);

  return (
    <Card title={t("examine.waveform")}>
      <div ref={containerRef} className="w-full" data-testid="waveform" />
      {error && <div role="alert" className="mt-2 text-xs text-bad">{error}</div>}
      <div className="mt-3 flex items-center gap-3">
        <button
          type="button"
          onClick={() => wsRef.current?.playPause()}
          aria-pressed={playing}
          className="control-btn min-w-[96px]"
        >
          {playing ? "❚❚ Pause" : "► Play"}
        </button>
        <span className="font-mono text-xs tabular-nums text-muted">
          {fmtDuration(time)} / {fmtDuration(duration)}
        </span>
        <label className="ml-auto flex items-center gap-2 text-xs text-muted">
          Zoom
          <input
            type="range" min={10} max={300} value={zoom}
            onChange={(e) => setZoom(Number(e.target.value))}
            className="range-control"
            aria-label="Waveform zoom"
          />
        </label>
      </div>
    </Card>
  );
}
