"use client";
import { useRef, useState } from "react";
import { uploadAudio, ApiError } from "@/lib/api";
import type { UploadAudioResponse } from "@/lib/schemas";
import { useT } from "@/lib/i18n";
import { fmtBytes } from "@/lib/format";
import { Card } from "@/components/Card";

export function UploadPanel({ onUploaded, consent, onConsentChange }: {
  onUploaded: (r: UploadAudioResponse) => void;
  consent: boolean;
  onConsentChange: (v: boolean) => void;
}): JSX.Element {
  const { t } = useT();
  const inputRef = useRef<HTMLInputElement>(null);
  const [progress, setProgress] = useState(0);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<UploadAudioResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleFile = async (file: File): Promise<void> => {
    setBusy(true); setError(null); setProgress(0);
    try {
      const r = await uploadAudio(file, setProgress);
      setResult(r);
      onUploaded(r);
    } catch (e) {
      setError(e instanceof ApiError ? `${e.code}: ${e.message}` : "upload failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card title={t("examine.upload")}>
      <input
        ref={inputRef}
        type="file"
        accept=".wav,.flac,audio/wav,audio/flac"
        aria-label={t("examine.upload")}
        className="block w-full text-sm text-muted file:mr-3 file:rounded file:border-0 file:bg-accent file:px-3 file:py-1.5 file:text-bg focus-ring"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) void handleFile(f);
        }}
      />
      {busy && (
        <div className="mt-3 h-2 w-full overflow-hidden rounded bg-panel-2" aria-hidden>
          <div className="h-full bg-accent" style={{ width: `${Math.round(progress * 100)}%` }} />
        </div>
      )}
      {result && (
        <dl className="mt-3 space-y-1 text-xs text-muted">
          <div className="flex justify-between"><dt>File</dt><dd className="text-text">{result.original_name}</dd></div>
          <div className="flex justify-between"><dt>Size</dt><dd className="font-mono tabular-nums text-text">{fmtBytes(result.size_bytes)}</dd></div>
          <div className="flex justify-between gap-2"><dt>SHA-256</dt><dd className="truncate font-mono text-text" title={result.sha256}>{result.sha256}</dd></div>
        </dl>
      )}
      {error && <div role="alert" className="mt-2 text-xs text-bad">{error}</div>}
      <label className="mt-3 flex items-start gap-2 text-sm text-muted">
        <input
          type="checkbox"
          checked={consent}
          onChange={(e) => onConsentChange(e.target.checked)}
          className="mt-0.5 h-4 w-4 accent-accent focus-ring"
        />
        <span>{t("examine.consent")}</span>
      </label>
    </Card>
  );
}
