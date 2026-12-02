"use client";
// Reference-source card: device health, a source selector (simulator / serial / TCP),
// Start/Stop and the latest-frequency readout. The readout is never stale: when the
// API returns null it shows an em dash and the API's note.
import { useCallback, useEffect, useRef, useState } from "react";
import {
  BACKEND_MODE, ApiError, getReferenceLatest, getReferenceStatus, listSerialPorts,
  startSerial, startSimulator, startTcp, stopReference,
} from "@/lib/api";
import type { ReferenceLatest, ReferenceStatus, SerialPort } from "@/lib/schemas";
import { useT } from "@/lib/i18n";
import { Card } from "@/components/Card";
import { DataKindBadge } from "@/components/DataKindBadge";

type Source = "simulator" | "serial" | "tcp";

export function DeviceCard(): JSX.Element | null {
  const { t } = useT();
  const [status, setStatus] = useState<ReferenceStatus | null>(null);
  const [latest, setLatest] = useState<ReferenceLatest | null>(null);
  const [ports, setPorts] = useState<SerialPort[]>([]);
  const [port, setPort] = useState("");
  const [host, setHost] = useState("127.0.0.1");
  const [tcpPort, setTcpPort] = useState("5555");
  const [source, setSource] = useState<Source>("simulator");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const load = useCallback(async (signal?: AbortSignal): Promise<void> => {
    try {
      const [next, reading] = await Promise.all([
        getReferenceStatus(signal),
        getReferenceLatest(signal).catch(() => null),
      ]);
      if (signal?.aborted) return;
      setStatus(next);
      setLatest(reading);
    } catch { /* keep the last known state; the next tick retries */ }
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    void load(ctrl.signal);
    return () => ctrl.abort();
  }, [load]);

  // Poll every 2 s ONLY while a session is active.
  useEffect(() => {
    if (!status?.active_session) return;
    const ctrl = new AbortController();
    timer.current = setTimeout(() => void load(ctrl.signal), 2000);
    return () => { ctrl.abort(); if (timer.current) clearTimeout(timer.current); };
  }, [status, load]);

  const act = async (fn: () => Promise<unknown>): Promise<void> => {
    setBusy(true); setError(null);
    try {
      await fn();
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? `${e.code}: ${e.message}` : "request failed");
    } finally {
      setBusy(false);
    }
  };

  const start = (): void => {
    if (source === "simulator") void act(() => startSimulator({ duration_s: 120, speedup: 20 }));
    else if (source === "serial") void act(() => startSerial({ port, baud: 921600 }));
    else void act(() => startTcp({ host, port: Number(tcpPort) }));
  };

  const showPorts = async (): Promise<void> => {
    await act(async () => {
      const list = await listSerialPorts();
      setPorts(list);
      if (!port && list.length > 0) setPort(list[0].device);
    });
  };

  if (BACKEND_MODE !== "integrated") return null;
  const device = status?.device;
  const active = status?.active_session ?? null;
  const simulated = device?.data_kind === "synthetic" || active?.data_kind === "synthetic";

  return (
    <Card title={t("live.device")} right={device ? <DataKindBadge kind={device.data_kind} /> : undefined}>
      {simulated && (
        <p className="mb-3 border border-warn bg-warn-soft px-3 py-2 text-sm font-semibold text-warn">
          {t("live.simulatedBanner")}
        </p>
      )}
      {!device ? (
        <p className="text-sm text-muted">{t("live.noReading")}</p>
      ) : (
        <table className="w-full text-sm">
          <tbody className="divide-y divide-border">
            <tr><td className="py-1 text-muted">{t("live.connected")}</td>
              <td className="text-right font-mono">{device.connected ? "yes" : "no"}</td></tr>
            <tr><td className="py-1 text-muted">id</td><td className="text-right font-mono text-xs">{device.device_id}</td></tr>
            <tr><td className="py-1 text-muted">{t("live.firmware")}</td>
              <td className="text-right font-mono text-xs">{device.firmware_version ?? "—"}</td></tr>
            <tr><td className="py-1 text-muted">{t("live.lastSeen")}</td>
              <td className="text-right font-mono text-xs">{device.last_seen_utc ?? "—"}</td></tr>
            <tr><td className="py-1 text-muted">{t("live.blocks")}</td>
              <td className="text-right font-mono tabular-nums">{device.blocks_received} / {device.blocks_dropped} {t("live.dropped")}</td></tr>
            <tr><td className="py-1 text-muted">CRC</td>
              <td className="text-right font-mono tabular-nums">{device.crc_errors}</td></tr>
          </tbody>
        </table>
      )}

      <div className="mt-3 space-y-2 border-t border-border pt-3">
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <label className="text-muted" htmlFor="reference-source">{t("live.source")}</label>
          <select id="reference-source" value={source} disabled={Boolean(active) || busy}
            onChange={(e) => setSource(e.target.value as Source)}
            className="min-h-[40px] rounded border border-input bg-panel px-2 text-sm text-text focus-ring">
            <option value="simulator">{t("live.source.simulator")}</option>
            <option value="serial">{t("live.source.serial")}</option>
            <option value="tcp">{t("live.source.tcp")}</option>
          </select>
          {source === "serial" && (
            <>
              <button type="button" onClick={() => void showPorts()} disabled={busy}
                className="min-h-[40px] rounded border border-input px-3 text-sm focus-ring">{t("live.ports")}</button>
              <select aria-label={t("live.port")} value={port} onChange={(e) => setPort(e.target.value)}
                className="min-h-[40px] rounded border border-input bg-panel px-2 text-sm text-text focus-ring">
                {ports.length === 0 && <option value="">—</option>}
                {ports.map((p) => <option key={p.device} value={p.device}>{p.device}</option>)}
              </select>
            </>
          )}
          {source === "tcp" && (
            <>
              <input aria-label={t("live.host")} value={host} onChange={(e) => setHost(e.target.value)}
                className="h-10 w-32 rounded border border-input bg-panel px-2 text-sm focus-ring" />
              <input aria-label={t("live.port")} value={tcpPort} onChange={(e) => setTcpPort(e.target.value)}
                className="h-10 w-20 rounded border border-input bg-panel px-2 text-sm focus-ring" />
            </>
          )}
          {active ? (
            <button type="button" onClick={() => void act(() => stopReference())} disabled={busy}
              className="min-h-[40px] rounded border border-bad bg-bad-soft px-3 text-sm font-semibold text-bad focus-ring disabled:opacity-40">
              {t("common.stop")}
            </button>
          ) : (
            <button type="button" onClick={start} disabled={busy || (source === "serial" && !port)}
              className="min-h-[40px] rounded bg-accent px-4 text-sm font-semibold text-bg hover:bg-accent-hover focus-ring disabled:opacity-40">
              {t("common.start")}
            </button>
          )}
        </div>
        <div className="flex items-baseline justify-between text-sm">
          <span className="text-muted">{t("live.latest")}</span>
          <span className="font-mono tabular-nums text-text">
            {latest?.frequency_hz === null || latest?.frequency_hz === undefined
              ? "—"
              : `${latest.frequency_hz.toFixed(4)} Hz`}
          </span>
        </div>
        {latest && latest.frequency_hz === null && (
          <p className="text-xs text-muted">{latest.note ?? t("live.noReading")}</p>
        )}
        {error && <p role="alert" className="text-xs text-bad">{error}</p>}
      </div>
    </Card>
  );
}
