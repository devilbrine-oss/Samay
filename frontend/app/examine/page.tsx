"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import {
  startExamination, pollJob, audioUrl, getQuality, getTrace, tryGet, ApiError,
  getRun, listReferenceSessions, BACKEND_MODE,
} from "@/lib/api";
import type {
  AnalysisRun, DemoScenario, EvidenceManifest, ExamineRequest, JobStatus, QualityResult,
  ExtractionResult, ReferenceSessionInfo, UploadAudioResponse,
} from "@/lib/schemas";
import { StateTimeline } from "@/components/examine/StateTimeline";
import { useT, type TKey } from "@/lib/i18n";
import { formatKathmandu } from "@/lib/format";
import { Card } from "@/components/Card";
import { JobProgress } from "@/components/JobProgress";
import { PlaceholderBanner } from "@/components/PlaceholderBanner";
import { DataKindBadge } from "@/components/DataKindBadge";
import { UploadPanel } from "@/components/examine/UploadPanel";
import { ScenarioPicker } from "@/components/examine/ScenarioPicker";
import { WaveformPlayer } from "@/components/examine/WaveformPlayer";
import { SpectrogramPlot } from "@/components/examine/SpectrogramPlot";
import { useEffect } from "react";

function toUtcIso(local: string): string | null {
  if (!local) return null;
  // datetime-local has no zone; interpret the wall-clock as UTC.
  return `${local}:00.000Z`;
}

export default function ExaminePage(): JSX.Element {
  const { t } = useT();
  const router = useRouter();
  const [upload, setUpload] = useState<UploadAudioResponse | null>(null);
  const [manifest, setManifest] = useState<EvidenceManifest | null>(null);
  const [runState, setRunState] = useState<AnalysisRun | null>(null);
  const [sessions, setSessions] = useState<ReferenceSessionInfo[]>([]);
  const [consent, setConsent] = useState(false);
  const [audioPath, setAudioPath] = useState("");
  const [referenceSource, setReferenceSource] = useState("");
  const [claimStart, setClaimStart] = useState("");
  const [claimEnd, setClaimEnd] = useState("");
  const [job, setJob] = useState<JobStatus | null>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeId, setActiveId] = useState("AN-PLACEHOLDER");
  const [quality, setQuality] = useState<QualityResult | null>(null);
  const [extraction, setExtraction] = useState<ExtractionResult | null>(null);
  // "Try a sample scenario" on the overview links here with ?scenarios=1.
  const [scenariosOpen, setScenariosOpen] = useState(false);

  useEffect(() => {
    setScenariosOpen(new URLSearchParams(window.location.search).get("scenarios") === "1");
  }, []);

  useEffect(() => {
    if (BACKEND_MODE !== "integrated") return;
    const ctrl = new AbortController();
    tryGet(() => listReferenceSessions(ctrl.signal))
      .then((rows) => { if (rows && !ctrl.signal.aborted) setSessions(rows); })
      .catch(() => undefined);
    return () => ctrl.abort();
  }, []);

  // Poll the run while it is in flight so the timeline reflects admitted transitions.
  useEffect(() => {
    if (!running || BACKEND_MODE !== "integrated" || activeId === "AN-PLACEHOLDER") return;
    const ctrl = new AbortController();
    let stopped = false;
    const tick = async (): Promise<void> => {
      try {
        const next = await getRun(activeId, ctrl.signal);
        if (!stopped) setRunState(next);
      } catch { /* transient: the next tick retries */ }
      if (!stopped) window.setTimeout(() => void tick(), 1200);
    };
    void tick();
    return () => { stopped = true; ctrl.abort(); };
  }, [running, activeId]);

  useEffect(() => {
    const ctrl = new AbortController();
    tryGet(() => getQuality(activeId, ctrl.signal)).then((q) => { if (!ctrl.signal.aborted) setQuality(q); }).catch(() => undefined);
    tryGet(() => getTrace(activeId, ctrl.signal)).then((x) => { if (!ctrl.signal.aborted) setExtraction(x); }).catch(() => undefined);
    return () => ctrl.abort();
  }, [activeId]);

  const onSelectScenario = (s: DemoScenario): void => {
    setAudioPath(s.audio_path);
    setReferenceSource(s.reference_source);
    if (s.claimed_interval_utc) {
      setClaimStart(s.claimed_interval_utc[0].slice(0, 16));
      setClaimEnd(s.claimed_interval_utc[1].slice(0, 16));
    }
  };

  const run = async (): Promise<void> => {
    setRunning(true); setError(null);
    const start = toUtcIso(claimStart);
    const end = toUtcIso(claimEnd);
    const req: ExamineRequest = {
      audio_path: audioPath || upload?.audio_path || "",
      reference_source: referenceSource,
      claimed_interval_utc: start && end ? [start, end] : null,
      evidence_id: manifest?.evidence_id ?? upload?.original_name ?? null,
    };
    try {
      const started = await startExamination(req);
      setActiveId(started.analysis_id);
      setJob(started);
      const done = await pollJob(started.analysis_id, { onUpdate: setJob });
      setJob(done);
      if (done.state === "completed" || done.state === "inconclusive") {
        router.push(`/matching?a=${done.analysis_id}`);
      }
    } catch (e) {
      setError(e instanceof ApiError ? `${e.code}: ${e.message}` : "examination failed");
    } finally {
      setRunning(false);
    }
  };

  const hasAudio = audioPath !== "" || upload !== null || manifest !== null;
  const canRun = consent && hasAudio && referenceSource !== "" && !running;
  const claimStartIso = toUtcIso(claimStart);
  const claimEndIso = toUtcIso(claimEnd);

  return (
    <div className="space-y-4">
      <PlaceholderBanner kind="placeholder" />
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="space-y-4">
          <UploadPanel
            onUploaded={(r) => { setUpload(r); setAudioPath(r.audio_path); }}
            onEvidence={(m) => setManifest(m)}
            consent={consent}
            onConsentChange={setConsent}
          />
          <ScenarioPicker onSelect={onSelectScenario} defaultOpen={scenariosOpen} />
          <Card title={t("examine.claimedInterval")}>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <label className="text-xs text-muted">Start
                <input type="datetime-local" value={claimStart} onChange={(e) => setClaimStart(e.target.value)}
                  className="mt-1 h-10 w-full rounded border border-input bg-panel px-2 text-sm text-text focus-ring" />
              </label>
              <label className="text-xs text-muted">End
                <input type="datetime-local" value={claimEnd} onChange={(e) => setClaimEnd(e.target.value)}
                  className="mt-1 h-10 w-full rounded border border-input bg-panel px-2 text-sm text-text focus-ring" />
              </label>
            </div>
            <div className="mt-2 text-xs text-muted">
              {t("examine.kathmanduHelper")}: {formatKathmandu(claimStartIso)} → {formatKathmandu(claimEndIso)}
            </div>
          </Card>
          <Card title={t("examine.referenceSource")}>
            <input type="text" value={referenceSource} onChange={(e) => setReferenceSource(e.target.value)}
              list="reference-sources" placeholder="datasets/reference/… or .csv"
              className="w-full rounded border border-border bg-panel-2 px-2 py-1 font-mono text-sm text-text focus-ring" />
            <datalist id="reference-sources">
              {sessions.map((s) => (
                <option key={s.session_id} value={s.path}>{s.session_id} · {s.data_kind}</option>
              ))}
            </datalist>
          </Card>
          <button type="button" onClick={() => void run()} disabled={!canRun}
            className="w-full rounded bg-accent px-4 py-2 font-semibold text-bg focus-ring disabled:opacity-40">
            {running ? t("common.loading") : t("common.run")}
          </button>
          {error && <div role="alert" className="text-sm text-bad">{error}</div>}
          {job && <Card title="Progress"><JobProgress job={job} /></Card>}
          {BACKEND_MODE === "integrated" && (running || runState) && <StateTimeline run={runState} />}
        </div>

        <div className="space-y-4">
          <WaveformPlayer src={audioUrl(activeId)} />
          <SpectrogramPlot id={activeId} extraction={extraction} />
          <Card title="Quality" right={quality ? <DataKindBadge kind="placeholder" /> : undefined}>
            {quality ? (
              <div className="space-y-3">
                <span className={`inline-flex rounded px-2 py-1 text-sm font-semibold ${quality.quality_class === "usable" ? "border border-ok text-ok" : quality.quality_class === "weak" ? "border border-warn text-warn" : "border border-bad text-bad"}`}>
                  {t(`quality.${quality.quality_class}` as TKey)}
                </span>
                {quality.quality_class !== "usable" && (
                  <div className="rounded border border-warn bg-warn-soft p-3 text-sm text-warn">{t("quality.insufficient")}</div>
                )}
                <ul className="space-y-1">
                  {quality.harmonic_quality.map((h) => (
                    <li key={h.harmonic} className="flex items-center gap-2 text-xs">
                      <span className="w-10 font-mono text-muted">k={h.harmonic}</span>
                      <div className="h-2 flex-1 overflow-hidden rounded bg-panel-2">
                        <div className="h-full bg-accent" style={{ width: `${Math.max(0, Math.min(100, ((h.snr_db_median ?? 0) / 30) * 100))}%` }} />
                      </div>
                      <span className="w-16 text-right font-mono tabular-nums text-text">{(h.snr_db_median ?? 0).toFixed(1)} dB</span>
                    </li>
                  ))}
                </ul>
                {quality.reasons.length > 0 && (
                  <ul className="list-disc pl-5 text-xs text-muted">{quality.reasons.map((r, i) => <li key={i}>{r}</li>)}</ul>
                )}
              </div>
            ) : <div className="text-sm text-muted">{t("common.none")}</div>}
          </Card>
        </div>
      </div>
    </div>
  );
}
