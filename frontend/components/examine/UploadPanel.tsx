"use client";
import { useRef, useState } from "react";
import clsx from "clsx";
import { uploadAudio, uploadEvidence, BACKEND_MODE, ApiError, toIsoUtc } from "@/lib/api";
import type { EvidenceManifest, UploadAudioResponse } from "@/lib/schemas";
import { useT } from "@/lib/i18n";
import { fmtBytes, fmtDuration, fmtHz } from "@/lib/format";
import { DataKindBadge } from "@/components/DataKindBadge";

type Fields = {
  consent_note: string;
  recording_start_utc: string;
  clock_uncertainty_ms: string;
  recorder_device: string;
  environment: string;
  source_distance_m: string;
  notes: string;
};

const EMPTY_FIELDS: Fields = {
  consent_note: "", recording_start_utc: "", clock_uncertainty_ms: "500",
  recorder_device: "", environment: "", source_distance_m: "", notes: "",
};

/**
 * Two intake paths behind one dropzone:
 *  - standalone: POST /api/science/upload-audio (unchanged),
 *  - integrated: POST /api/evidence/upload and the returned manifest drives the run.
 * The dropzone is locked until consent is recorded, and says so.
 */
export function UploadPanel({ onUploaded, onEvidence, onFileSelected, consent, onConsentChange, disabled }: {
  onUploaded: (r: UploadAudioResponse) => void;
  onEvidence?: (m: EvidenceManifest) => void;
  onFileSelected?: (f: File) => void;
  consent: boolean;
  onConsentChange: (v: boolean) => void;
  disabled?: boolean;
}): JSX.Element {
  const { t } = useT();
  const integrated = BACKEND_MODE === "integrated";
  const inputRef = useRef<HTMLInputElement>(null);
  const [progress, setProgress] = useState(0);
  const [busy, setBusy] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [result, setResult] = useState<UploadAudioResponse | null>(null);
  const [manifest, setManifest] = useState<EvidenceManifest | null>(null);
  const [fields, setFields] = useState<Fields>(EMPTY_FIELDS);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [micRecording, setMicRecording] = useState(false);
  const [micSeconds, setMicSeconds] = useState(0);
  const micRef = useRef<{
    ctx: AudioContext;
    stream: MediaStream;
    proc: ScriptProcessorNode;
    chunks: Float32Array[];
    timer: number;
    sampleRate: number;
  } | null>(null);

  const locked = !consent || busy || Boolean(disabled);
  const hash = manifest?.sha256 ?? result?.sha256 ?? null;
  const name = manifest?.original_filename ?? result?.original_name ?? null;

  const setField = (key: keyof Fields) =>
    (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>): void =>
      setFields((prev) => ({ ...prev, [key]: e.target.value }));

  const handleFile = async (file: File): Promise<void> => {
    setBusy(true); setError(null); setProgress(0);
    onFileSelected?.(file);
    try {
      if (integrated) {
        if (!consent) throw new ApiError(400, "CONSENT_REQUIRED", "consent is required to analyse audio");
        const m = await uploadEvidence(file, {
          consent_recorded: true,
          consent_note: fields.consent_note || undefined,
          recording_start_utc: fields.recording_start_utc ? toIsoUtc(fields.recording_start_utc) : undefined,
          clock_uncertainty_ms: fields.clock_uncertainty_ms ? Number(fields.clock_uncertainty_ms) : undefined,
          recorder_device: fields.recorder_device || undefined,
          environment: fields.environment || undefined,
          source_distance_m: fields.source_distance_m ? Number(fields.source_distance_m) : undefined,
          notes: fields.notes || undefined,
        }, setProgress);
        setManifest(m);
        setResult(null);
        onEvidence?.(m);
      } else {
        const r = await uploadAudio(file, setProgress);
        setResult(r);
        setManifest(null);
        onUploaded(r);
      }
    } catch (e) {
      setError(e instanceof ApiError ? `${e.code}: ${e.message}` : "upload failed");
    } finally {
      setBusy(false);
    }
  };

  const replaceFile = (): void => {
    setManifest(null);
    setResult(null);
    setError(null);
    setProgress(0);
    inputRef.current?.click();
  };

  const copyHash = async (): Promise<void> => {
    if (!hash) return;
    try {
      await navigator.clipboard.writeText(hash);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  };

  const encodeWav = (chunks: Float32Array[], sampleRate: number): Blob => {
    const totalLen = chunks.reduce((sum, c) => sum + c.length, 0);
    const buffer = new ArrayBuffer(44 + totalLen * 2);
    const view = new DataView(buffer);
    const writeStr = (off: number, s: string): void => {
      for (let i = 0; i < s.length; i++) view.setUint8(off + i, s.charCodeAt(i));
    };
    writeStr(0, "RIFF");
    view.setUint32(4, 36 + totalLen * 2, true);
    writeStr(8, "WAVE");
    writeStr(12, "fmt ");
    view.setUint32(16, 16, true);
    view.setUint16(20, 1, true);
    view.setUint16(22, 1, true);
    view.setUint32(24, sampleRate, true);
    view.setUint32(28, sampleRate * 2, true);
    view.setUint16(32, 2, true);
    view.setUint16(34, 16, true);
    writeStr(36, "data");
    view.setUint32(40, totalLen * 2, true);
    let offset = 44;
    for (const chunk of chunks) {
      for (let i = 0; i < chunk.length; i++) {
        const s = Math.max(-1, Math.min(1, chunk[i]));
        view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
        offset += 2;
      }
    }
    return new Blob([buffer], { type: "audio/wav" });
  };

  const startBrowserMic = async (): Promise<void> => {
    if (!consent || busy || disabled) return;
    setError(null);
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false },
      });
      const ctx = new AudioContext();
      const source = ctx.createMediaStreamSource(stream);
      const proc = ctx.createScriptProcessor(4096, 1, 1);
      const chunks: Float32Array[] = [];
      proc.onaudioprocess = (ev) => {
        chunks.push(new Float32Array(ev.inputBuffer.getChannelData(0)));
      };
      source.connect(proc);
      proc.connect(ctx.destination);
      const started = Date.now();
      const timer = window.setInterval(() => {
        setMicSeconds((Date.now() - started) / 1000);
      }, 250);
      micRef.current = { ctx, stream, proc, chunks, timer, sampleRate: ctx.sampleRate };
      setMicSeconds(0);
      setMicRecording(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Microphone access failed");
    }
  };

  const stopBrowserMic = async (): Promise<void> => {
    const rec = micRef.current;
    if (!rec) return;
    micRef.current = null;
    window.clearInterval(rec.timer);
    rec.proc.disconnect();
    rec.stream.getTracks().forEach((tr) => tr.stop());
    await rec.ctx.close();
    setMicRecording(false);
    const wavBlob = encodeWav(rec.chunks, rec.sampleRate);
    const stamp = new Date().toISOString().replace(/[:.]/g, "-");
    const file = new File([wavBlob], `mic-${stamp}.wav`, { type: "audio/wav" });
    await handleFile(file);
  };

  return (
    <div className="space-y-3">
      <label className="flex items-start gap-2.5 text-sm text-text">
        <input
          type="checkbox"
          checked={consent}
          onChange={(e) => onConsentChange(e.target.checked)}
          className="mt-0.5 h-4 w-4 accent-accent focus-ring"
        />
        <span>{t("examine.consent")}</span>
      </label>

      {!name && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-border bg-panel-2 px-3 py-2">
          <div className="text-xs text-muted">
            {micRecording
              ? `Recording from laptop microphone… ${micSeconds.toFixed(1)} s (1:1 real-time WAV)`
              : "Record 1:1 real-time WAV directly from your laptop microphone (no serial bottleneck)."}
          </div>
          {micRecording ? (
            <button
              type="button"
              onClick={() => void stopBrowserMic()}
              className="min-h-[40px] rounded border border-bad bg-bad-soft px-3 text-xs font-semibold text-bad focus-ring"
            >
              Stop &amp; use recording
            </button>
          ) : (
            <button
              type="button"
              disabled={locked}
              onClick={() => void startBrowserMic()}
              className="min-h-[40px] rounded border border-accent bg-accent-soft px-3 text-xs font-semibold text-accent focus-ring disabled:cursor-not-allowed disabled:opacity-40"
            >
              Record laptop mic
            </button>
          )}
        </div>
      )}

      {!name && (
        <button
          type="button"
          onClick={() => inputRef.current?.click()}
          onDragOver={(e) => { if (!locked) { e.preventDefault(); setDragging(true); } }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragging(false);
            if (locked) return;
            const f = e.dataTransfer.files?.[0];
            if (f) void handleFile(f);
          }}
          disabled={locked}
          aria-describedby="dropzone-hint"
          className={clsx(
            "flex w-full flex-col items-center justify-center gap-1.5 rounded border-2 border-dashed px-4 py-8 text-center transition-colors focus-ring",
            locked
              ? "border-border bg-panel-2 text-muted"
              : dragging
                ? "border-accent bg-accent-soft text-text"
                : "border-input text-text hover:border-accent hover:bg-panel-2",
          )}
        >
          <svg viewBox="0 0 24 24" width="22" height="22" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
            <path d="M12 16V4M7 9l5-5 5 5M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3" />
          </svg>
          <span className="text-sm font-medium">
            {!consent ? t("examine.consentLocked") : t("examine.dragHint")}
          </span>
          <span id="dropzone-hint" className="text-xs text-muted">{t("examine.formats")}</span>

          {busy && (
            <span className="mt-2 block w-full max-w-xs" aria-hidden>
              <span className="block h-1.5 w-full overflow-hidden rounded-full bg-panel-2">
                <span className="block h-full bg-accent transition-all" style={{ width: `${Math.round(progress * 100)}%` }} />
              </span>
              <span className="mt-1 block text-xs tabular-nums text-muted">{Math.round(progress * 100)}%</span>
            </span>
          )}
        </button>
      )}

      <input
        ref={inputRef}
        type="file"
        accept=".wav,.flac,audio/wav,audio/flac"
        aria-label={t("examine.upload")}
        disabled={locked}
        className="sr-only"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) void handleFile(f);
        }}
      />

      {name && (
        <div data-testid="evidence-card" className="rounded border border-border bg-panel-2 p-3">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div className="min-w-0">
              <p className="truncate text-sm font-semibold text-text" title={name}>{name}</p>
              {manifest && <p className="mt-0.5 font-mono text-xs text-muted">{manifest.evidence_id}</p>}
            </div>
            <div className="flex items-center gap-2">
              {manifest && <DataKindBadge kind={manifest.data_kind} />}
              <button type="button" onClick={replaceFile} className="min-h-[40px] rounded px-2 text-sm font-medium text-accent underline underline-offset-2 hover:bg-panel focus-ring">
                {t("examine.replaceFile")}
              </button>
            </div>
          </div>

          <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-4">
            <div>
              <dt className="text-muted">{t("evidence.duration")}</dt>
              <dd className="font-mono tabular-nums text-text">
                {manifest?.duration_s != null ? fmtDuration(manifest.duration_s) : "—"}
              </dd>
            </div>
            <div>
              <dt className="text-muted">Hz</dt>
              <dd className="font-mono tabular-nums text-text">{fmtHz(manifest?.sample_rate_hz ?? null, 0)}</dd>
            </div>
            <div>
              <dt className="text-muted">{t("evidence.size")}</dt>
              <dd className="font-mono tabular-nums text-text">
                {fmtBytes(manifest?.size_bytes ?? result?.size_bytes ?? null)}
              </dd>
            </div>
            <div className="min-w-0">
              <dt className="text-muted">SHA-256</dt>
              <dd className="flex items-center gap-1.5">
                <span className="truncate font-mono text-text" title={hash ?? ""}>{hash ? `${hash.slice(0, 12)}…` : "—"}</span>
                {hash && (
                  <button type="button" onClick={() => void copyHash()} className="shrink-0 rounded px-1 text-accent underline underline-offset-2 focus-ring">
                    {copied ? t("examine.copied") : t("examine.copy")}
                  </button>
                )}
              </dd>
            </div>
          </dl>

          <p className="mt-2 text-xs leading-relaxed text-muted">{t("evidence.hashNote")}</p>
        </div>
      )}

      {manifest?.duplicate_of && (
        <p className="border border-info bg-info-soft px-3 py-2 text-sm text-info">
          {t("upload.duplicate")}: <span className="font-mono">{manifest.duplicate_of}</span>
        </p>
      )}

      {error && <div role="alert" className="text-sm text-bad">{error}</div>}

      {integrated && (
        <details className="rounded border border-border">
          <summary className="min-h-[40px] cursor-pointer select-none px-3 py-2 text-sm font-medium text-text focus-ring">
            {t("examine.addDetails")}
          </summary>
          <div className="grid grid-cols-1 gap-3 border-t border-border p-3 sm:grid-cols-2">
            <label className="text-sm text-text">{t("upload.recordingStart")}
              <input type="datetime-local" value={fields.recording_start_utc} onChange={setField("recording_start_utc")}
                className="mt-1 h-10 w-full rounded border border-input bg-panel px-2 text-sm text-text focus-ring" />
              <span className="mt-1 block text-xs text-muted">{t("upload.help.recordingStart")}</span>
            </label>
            <label className="text-sm text-text">{t("upload.clockUncertainty")}
              <input type="number" min={0} value={fields.clock_uncertainty_ms} onChange={setField("clock_uncertainty_ms")}
                className="mt-1 h-10 w-full rounded border border-input bg-panel px-2 text-sm text-text focus-ring" />
              <span className="mt-1 block text-xs text-muted">{t("upload.help.clockUncertainty")}</span>
            </label>
            <label className="text-sm text-text">{t("upload.recorder")}
              <input type="text" value={fields.recorder_device} onChange={setField("recorder_device")}
                className="mt-1 h-10 w-full rounded border border-input bg-panel px-2 text-sm text-text focus-ring" />
              <span className="mt-1 block text-xs text-muted">{t("upload.help.recorder")}</span>
            </label>
            <label className="text-sm text-text">{t("upload.environment")}
              <input type="text" value={fields.environment} onChange={setField("environment")}
                className="mt-1 h-10 w-full rounded border border-input bg-panel px-2 text-sm text-text focus-ring" />
              <span className="mt-1 block text-xs text-muted">{t("upload.help.environment")}</span>
            </label>
            <label className="text-sm text-text">{t("upload.distance")}
              <input type="number" min={0} step="0.1" value={fields.source_distance_m} onChange={setField("source_distance_m")}
                className="mt-1 h-10 w-full rounded border border-input bg-panel px-2 text-sm text-text focus-ring" />
              <span className="mt-1 block text-xs text-muted">{t("upload.help.distance")}</span>
            </label>
            <label className="text-sm text-text">{t("upload.consentNote")}
              <input type="text" value={fields.consent_note} onChange={setField("consent_note")}
                className="mt-1 h-10 w-full rounded border border-input bg-panel px-2 text-sm text-text focus-ring" />
              <span className="mt-1 block text-xs text-muted">{t("upload.help.consentNote")}</span>
            </label>
            <label className="text-sm text-text sm:col-span-2">{t("upload.notes")}
              <textarea rows={2} value={fields.notes} onChange={setField("notes")}
                className="mt-1 w-full rounded border border-input bg-panel px-2 py-1.5 text-sm text-text focus-ring" />
              <span className="mt-1 block text-xs text-muted">{t("upload.help.notes")}</span>
            </label>
          </div>
        </details>
      )}
    </div>
  );
}
