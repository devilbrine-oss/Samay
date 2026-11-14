"use client";
import { useRef, useState } from "react";
import { uploadAudio, uploadEvidence, BACKEND_MODE, ApiError, toIsoUtc } from "@/lib/api";
import type { EvidenceManifest, UploadAudioResponse } from "@/lib/schemas";
import { useT } from "@/lib/i18n";
import { fmtBytes } from "@/lib/format";
import { Card } from "@/components/Card";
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
 * Two intake paths behind one panel:
 *  - standalone: POST /api/science/upload-audio (unchanged),
 *  - integrated: POST /api/evidence/upload and the returned manifest drives the run.
 */
export function UploadPanel({ onUploaded, onEvidence, consent, onConsentChange }: {
  onUploaded: (r: UploadAudioResponse) => void;
  onEvidence?: (m: EvidenceManifest) => void;
  consent: boolean;
  onConsentChange: (v: boolean) => void;
}): JSX.Element {
  const { t } = useT();
  const integrated = BACKEND_MODE === "integrated";
  const inputRef = useRef<HTMLInputElement>(null);
  const [progress, setProgress] = useState(0);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<UploadAudioResponse | null>(null);
  const [manifest, setManifest] = useState<EvidenceManifest | null>(null);
  const [fields, setFields] = useState<Fields>(EMPTY_FIELDS);
  const [error, setError] = useState<string | null>(null);

  const set = (key: keyof Fields) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>): void =>
    setFields((prev) => ({ ...prev, [key]: e.target.value }));

  const handleFile = async (file: File): Promise<void> => {
    setBusy(true); setError(null); setProgress(0);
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
        onEvidence?.(m);
      } else {
        const r = await uploadAudio(file, setProgress);
        setResult(r);
        onUploaded(r);
      }
    } catch (e) {
      setError(e instanceof ApiError ? `${e.code}: ${e.message}` : "upload failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card title={t("examine.upload")}>
      <label className="mb-3 flex items-start gap-2 text-sm text-muted">
        <input
          type="checkbox"
          checked={consent}
          onChange={(e) => onConsentChange(e.target.checked)}
          className="mt-0.5 h-4 w-4 accent-accent focus-ring"
        />
        <span>{t("examine.consent")}</span>
      </label>
      <input
        ref={inputRef}
        type="file"
        accept=".wav,.flac,audio/wav,audio/flac"
        aria-label={t("examine.upload")}
        disabled={integrated && !consent}
        className="block w-full text-sm text-muted file:mr-3 file:rounded file:border-0 file:bg-accent file:px-3 file:py-1.5 file:text-bg focus-ring disabled:opacity-40"
        onChange={(e) => {
          const f = e.target.files?.[0];
          if (f) void handleFile(f);
        }}
      />
      {integrated && (
        <details className="mt-3 text-xs text-muted">
          <summary className="cursor-pointer select-none">{t("upload.optional")}</summary>
          <div className="mt-2 grid grid-cols-1 gap-2 sm:grid-cols-2">
            <label>{t("upload.recordingStart")}
              <input type="datetime-local" value={fields.recording_start_utc} onChange={set("recording_start_utc")}
                className="mt-1 w-full rounded border border-border bg-panel-2 px-2 py-1 text-sm text-text focus-ring" />
            </label>
            <label>{t("upload.clockUncertainty")}
              <input type="number" min={0} value={fields.clock_uncertainty_ms} onChange={set("clock_uncertainty_ms")}
                className="mt-1 w-full rounded border border-border bg-panel-2 px-2 py-1 text-sm text-text focus-ring" />
            </label>
            <label>{t("upload.recorder")}
              <input type="text" value={fields.recorder_device} onChange={set("recorder_device")}
                className="mt-1 w-full rounded border border-border bg-panel-2 px-2 py-1 text-sm text-text focus-ring" />
            </label>
            <label>{t("upload.environment")}
              <input type="text" value={fields.environment} onChange={set("environment")}
                className="mt-1 w-full rounded border border-border bg-panel-2 px-2 py-1 text-sm text-text focus-ring" />
            </label>
            <label>{t("upload.distance")}
              <input type="number" min={0} step="0.1" value={fields.source_distance_m} onChange={set("source_distance_m")}
                className="mt-1 w-full rounded border border-border bg-panel-2 px-2 py-1 text-sm text-text focus-ring" />
            </label>
            <label>{t("upload.consentNote")}
              <input type="text" value={fields.consent_note} onChange={set("consent_note")}
                className="mt-1 w-full rounded border border-border bg-panel-2 px-2 py-1 text-sm text-text focus-ring" />
            </label>
            <label className="sm:col-span-2">{t("upload.notes")}
              <textarea rows={2} value={fields.notes} onChange={set("notes")}
                className="mt-1 w-full rounded border border-border bg-panel-2 px-2 py-1 text-sm text-text focus-ring" />
            </label>
          </div>
        </details>
      )}
      {busy && (
        <div className="mt-3 h-2 w-full overflow-hidden rounded bg-panel-2" aria-hidden>
          <div className="h-full bg-accent" style={{ width: `${Math.round(progress * 100)}%` }} />
        </div>
      )}
      {manifest && (
        <dl data-testid="evidence-card" className="mt-3 space-y-1 text-xs text-muted">
          <div className="flex justify-between gap-2">
            <dt>{t("evidence.id")}</dt>
            <dd className="flex items-center gap-2 font-mono text-text">{manifest.evidence_id}
              <DataKindBadge kind={manifest.data_kind} /></dd>
          </div>
          <div className="flex justify-between"><dt>{t("evidence.size")}</dt>
            <dd className="font-mono tabular-nums text-text">{fmtBytes(manifest.size_bytes)}</dd></div>
          <div className="flex justify-between"><dt>{t("evidence.duration")}</dt>
            <dd className="font-mono tabular-nums text-text">{manifest.duration_s ? `${manifest.duration_s.toFixed(2)} s` : "—"}</dd></div>
          <div className="flex justify-between"><dt>Hz</dt>
            <dd className="font-mono tabular-nums text-text">{manifest.sample_rate_hz ?? "—"}</dd></div>
          <div className="flex justify-between gap-2"><dt>SHA-256</dt>
            <dd className="truncate font-mono text-text" title={manifest.sha256}>{manifest.sha256}</dd></div>
          {manifest.duplicate_of && (
            <div className="flex justify-between gap-2"><dt>{t("upload.duplicate")}</dt>
              <dd className="font-mono text-text">{manifest.duplicate_of}</dd></div>
          )}
          <p className="pt-1 text-[11px] leading-snug text-muted">{t("evidence.hashNote")}</p>
        </dl>
      )}
      {result && (
        <dl className="mt-3 space-y-1 text-xs text-muted">
          <div className="flex justify-between"><dt>File</dt><dd className="text-text">{result.original_name}</dd></div>
          <div className="flex justify-between"><dt>Size</dt><dd className="font-mono tabular-nums text-text">{fmtBytes(result.size_bytes)}</dd></div>
          <div className="flex justify-between gap-2"><dt>SHA-256</dt><dd className="truncate font-mono text-text" title={result.sha256}>{result.sha256}</dd></div>
        </dl>
      )}
      {error && <div role="alert" className="mt-2 text-xs text-bad">{error}</div>}
    </Card>
  );
}
