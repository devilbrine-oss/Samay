"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { ApiError, startEspCapture, stopEspCapture } from "@/lib/api";
import type { EspMicTake } from "@/lib/schemas";
import { useT } from "@/lib/i18n";
import { fmtDuration } from "@/lib/format";

// The reader gets a sentence, the raw code stays folded underneath.
function classify(e: unknown): { key: string; detail: string } {
  if (e instanceof ApiError) {
    const detail = `${e.code} · HTTP ${e.status || "—"}`;
    if (e.code === "NO_ACTIVE_SESSION") return { key: "errors.noSession", detail };
    if (e.code === "AUDIO_EMPTY") return { key: "errors.audioEmpty", detail };
    if (e.code === "SESSION_ACTIVE") return { key: "errors.sessionActive", detail };
    if (e.code === "NETWORK" || e.status === 0) return { key: "errors.offline", detail };
    if (e.status === 504 || e.code === "DEVICE_TIMEOUT") return { key: "errors.timeout", detail };
    return { key: "errors.internal", detail };
  }
  return { key: "errors.offline", detail: e instanceof Error ? e.message : String(e) };
}

function clock(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}:${s.toString().padStart(2, "0")}`;
}

/**
 * Records through the ESP32's microphone. The audio frames share the transport
 * with the grid reference, so a reference session must be running; the panel
 * says that plainly instead of failing at the end of the take.
 */
export function LiveRecordPanel({ consent, disabled, onCaptured }: {
  consent: boolean;
  disabled: boolean;
  onCaptured: (take: EspMicTake) => void;
}): JSX.Element {
  const { t } = useT();
  const [recording, setRecording] = useState(false);
  const [busy, setBusy] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [take, setTake] = useState<EspMicTake | null>(null);
  const [error, setError] = useState<{ key: string; detail: string } | null>(null);
  const startedAt = useRef<number | null>(null);

  useEffect(() => {
    if (!recording) return;
    const id = window.setInterval(() => {
      setSeconds(startedAt.current ? (Date.now() - startedAt.current) / 1000 : 0);
    }, 250);
    return () => window.clearInterval(id);
  }, [recording]);

  const start = async (): Promise<void> => {
    setBusy(true);
    setError(null);
    setTake(null);
    try {
      await startEspCapture();
      startedAt.current = Date.now();
      setSeconds(0);
      setRecording(true);
    } catch (e) {
      setError(classify(e));
    } finally {
      setBusy(false);
    }
  };

  const stop = async (): Promise<void> => {
    setBusy(true);
    try {
      const captured = await stopEspCapture();
      setTake(captured);
      onCaptured(captured);
      setError(null);
    } catch (e) {
      setError(classify(e));
    } finally {
      setRecording(false);
      startedAt.current = null;
      setBusy(false);
    }
  };

  const blocked = disabled || busy || !consent;

  return (
    <div className="rounded border border-border bg-panel-2 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <h3 className="text-sm font-semibold text-text">{t("record.live.title")}</h3>
          <p className="mt-0.5 text-xs leading-relaxed text-muted">{t("record.live.hint")}</p>
        </div>
        {recording && (
          <span className="flex items-center gap-2 font-mono text-sm text-bad">
            <span aria-hidden className="live-dot h-2.5 w-2.5 rounded-full bg-bad" />
            {t("record.live.recording")} {clock(seconds)}
          </span>
        )}
      </div>

      <div className="mt-2 flex flex-wrap items-center gap-2">
        {!recording ? (
          <button
            type="button"
            onClick={() => void start()}
            disabled={blocked}
            className="min-h-[40px] rounded border border-accent bg-accent px-4 text-sm font-semibold text-bg hover:bg-accent-hover focus-ring disabled:cursor-not-allowed disabled:opacity-40"
          >
            {t("record.live.start")}
          </button>
        ) : (
          <button
            type="button"
            onClick={() => void stop()}
            disabled={busy}
            className="min-h-[40px] rounded border border-bad bg-bad-soft px-4 text-sm font-semibold text-bad focus-ring disabled:opacity-40"
          >
            {t("record.live.stop")}
          </button>
        )}
        {!consent && <span className="text-xs text-muted">{t("record.live.consent")}</span>}
        <Link href="/live" className="text-xs font-semibold text-accent underline focus-ring">
          {t("record.live.openLive")}
        </Link>
      </div>

      <p className="mt-2 text-xs leading-relaxed text-muted">{t("record.live.note")}</p>

      {take && (
        <div className="mt-2 rounded border border-ok bg-ok-soft px-3 py-2 text-xs text-text">
          <span className="font-semibold">{t("record.live.take")}</span>
          {" · "}
          {t("record.live.length")}: <span className="font-mono">{fmtDuration(take.duration_s)}</span>
          {" · "}
          {t("record.live.blocks")}: <span className="font-mono">{take.blocks}</span>
          {" · "}
          {t("record.live.gaps")}: <span className="font-mono">{take.gaps}</span>
        </div>
      )}

      {error && (
        <div role="alert" className="mt-2 rounded border border-bad bg-bad-soft px-3 py-2 text-xs text-text">
          {t(error.key as Parameters<typeof t>[0])}
          <details className="mt-1">
            <summary className="cursor-pointer text-muted">{t("common.technicalDetails")}</summary>
            <code className="block font-mono text-muted">{error.detail}</code>
          </details>
        </div>
      )}
    </div>
  );
}
