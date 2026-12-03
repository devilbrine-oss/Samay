"use client";
import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  startExamination, pollJob, audioUrl, getQuality, getTrace, tryGet, ApiError,
  getFinal, getRun, listReferenceSessions, BACKEND_MODE,
} from "@/lib/api";
import type {
  AnalysisRun, DemoScenario, EvidenceManifest, ExamineRequest, FinalResult, JobStatus,
  QualityResult, ExtractionResult, ReferenceSessionInfo, UploadAudioResponse,
} from "@/lib/schemas";
import { useT } from "@/lib/i18n";
import { formatKathmandu, formatUtc } from "@/lib/format";
import { useAnalysis } from "@/lib/useAnalysis";
import type { ClaimZone } from "@/lib/timeZone";
import { Card } from "@/components/Card";
import { StepCard } from "@/components/examine/StepCard";
import { UploadPanel } from "@/components/examine/UploadPanel";
import { LiveRecordPanel } from "@/components/examine/LiveRecordPanel";
import { ClaimStep } from "@/components/examine/ClaimStep";
import { ReferenceStep } from "@/components/examine/ReferenceStep";
import { RunStep, type MissingItem } from "@/components/examine/RunStep";
import { ScenarioPicker } from "@/components/examine/ScenarioPicker";
import { WaveformPlayer } from "@/components/examine/WaveformPlayer";
import { SpectrogramPlot } from "@/components/examine/SpectrogramPlot";
import { QualityCard } from "@/components/examine/QualityCard";
import { ExaminationProgress } from "@/components/examine/ExaminationProgress";
import { ResultCard } from "@/components/examine/ResultCard";
import { StateTimeline } from "@/components/examine/StateTimeline";

const PLACEHOLDER_ID = "AN-PLACEHOLDER";

export default function ExaminePage(): JSX.Element {
  const { t } = useT();
  const router = useRouter();
  const { setAnalysisId } = useAnalysis();

  const [upload, setUpload] = useState<UploadAudioResponse | null>(null);
  const [manifest, setManifest] = useState<EvidenceManifest | null>(null);
  const [localFile, setLocalFile] = useState<File | null>(null);
  const [localUrl, setLocalUrl] = useState<string | null>(null);
  const [sessions, setSessions] = useState<ReferenceSessionInfo[]>([]);
  const [consent, setConsent] = useState(false);
  const [audioPath, setAudioPath] = useState("");
  const [referenceSource, setReferenceSource] = useState("");
  const [zone, setZone] = useState<ClaimZone>("npt");
  const [claimStartUtc, setClaimStartUtc] = useState<string | null>(null);
  const [claimEndUtc, setClaimEndUtc] = useState<string | null>(null);
  const [noClaim, setNoClaim] = useState(false);
  const [scenarioTitle, setScenarioTitle] = useState<string | null>(null);
  const [runState, setRunState] = useState<AnalysisRun | null>(null);
  const [job, setJob] = useState<JobStatus | null>(null);
  const [running, setRunning] = useState(false);
  const [startedAt, setStartedAt] = useState<number | null>(null);
  const [result, setResult] = useState<FinalResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [activeId, setActiveId] = useState(PLACEHOLDER_ID);
  const [quality, setQuality] = useState<QualityResult | null>(null);
  const [extraction, setExtraction] = useState<ExtractionResult | null>(null);
  const [scenariosOpen, setScenariosOpen] = useState(false);
  const [liveDuration, setLiveDuration] = useState<number | null>(null);

  // "Try a sample scenario" on the overview links here with ?scenarios=1.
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

  // Newest measured session by default; if only synthetic ones exist, newest of those.
  useEffect(() => {
    if (sessions.length === 0) return;
    setReferenceSource((current) => {
      if (current) return current;
      const measured = sessions.filter((s) => s.data_kind === "measured");
      const pool = measured.length > 0 ? measured : sessions;
      const newest = [...pool].sort((a, b) => (b.created_utc ?? "").localeCompare(a.created_utc ?? ""))[0];
      return newest?.path ?? "";
    });
  }, [sessions]);

  // A local object URL lets the waveform appear before any examination runs.
  useEffect(() => {
    if (!localFile) {
      setLocalUrl(null);
      return;
    }
    const url = URL.createObjectURL(localFile);
    setLocalUrl(url);
    return () => URL.revokeObjectURL(url);
  }, [localFile]);

  const realId = activeId === PLACEHOLDER_ID ? null : activeId;

  // The placeholder ID is never queried: nothing is rendered for it.
  useEffect(() => {
    if (!realId) return;
    const ctrl = new AbortController();
    tryGet(() => getQuality(realId, ctrl.signal)).then((q) => { if (!ctrl.signal.aborted) setQuality(q); }).catch(() => undefined);
    tryGet(() => getTrace(realId, ctrl.signal)).then((x) => { if (!ctrl.signal.aborted) setExtraction(x); }).catch(() => undefined);
    return () => ctrl.abort();
  }, [realId]);

  useEffect(() => {
    if (!running || !realId) return;
    const ctrl = new AbortController();
    let stopped = false;
    const tick = async (): Promise<void> => {
      try {
        const next = await getRun(realId, ctrl.signal);
        if (!stopped) setRunState(next);
      } catch { /* transient: the next tick retries */ }
      if (!stopped) window.setTimeout(() => void tick(), 1200);
    };
    void tick();
    return () => { stopped = true; ctrl.abort(); };
  }, [running, realId]);

  const onSelectScenario = (s: DemoScenario): void => {
    setAudioPath(s.audio_path);
    setReferenceSource(s.reference_source);
    setScenarioTitle(s.title);
    if (s.claimed_interval_utc) {
      setClaimStartUtc(s.claimed_interval_utc[0]);
      setClaimEndUtc(s.claimed_interval_utc[1]);
      setNoClaim(false);
    }
  };

  const run = async (): Promise<void> => {
    setRunning(true);
    setError(null);
    setResult(null);
    setStartedAt(Date.now());
    const start = noClaim ? null : claimStartUtc;
    const end = noClaim ? null : claimEndUtc;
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
      // Stay on this page: the verdict appears in place.
      setAnalysisId(started.analysis_id);
      const f = await tryGet(() => getFinal(started.analysis_id));
      setResult(f);
    } catch (e) {
      setError(e instanceof ApiError ? `${e.code}: ${e.message}` : "examination failed");
    } finally {
      setRunning(false);
    }
  };

  const hasRecording = Boolean(localFile || manifest || upload || audioPath);
  const fileName =
    manifest?.original_filename ?? upload?.original_name ?? (audioPath ? audioPath.split("/").pop() ?? null : null);
  const claimDone = noClaim || Boolean(claimStartUtc && claimEndUtc);
  const durationS = manifest?.duration_s ?? liveDuration;

  const missing: MissingItem[] = [];
  if (!consent) missing.push({ key: "consent", target: "#step-1" });
  if (!hasRecording) missing.push({ key: "recording", target: "#step-1" });
  if (!referenceSource) missing.push({ key: "reference", target: "#step-3" });

  const claimLabel = noClaim
    ? t("examine.claim.noClaim")
    : claimStartUtc && claimEndUtc
      ? `${formatUtc(claimStartUtc)} → ${formatUtc(claimEndUtc)} · ${formatKathmandu(claimStartUtc)} → ${formatKathmandu(claimEndUtc)}`
      : "—";

  const jobFailed = job?.state === "failed" && !result;
  const early = Boolean(
    result && (result.status === "TECHNICAL_FAILURE" || result.enf_detected === false || result.quality_class === "unusable"),
  );
  const resultKind = result?.data_provenance.audio ?? manifest?.data_kind ?? extraction?.audio.data_kind ?? null;

  const openResult = (route: "/matching" | "/edits" | "/reports"): void => {
    const id = result?.analysis_id ?? realId;
    router.push(id ? `${route}?a=${id}` : route);
  };

  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
      {/* Left: the form, in the order an examiner works. */}
      <div className="space-y-4">
        <ScenarioPicker
          onSelect={onSelectScenario}
          defaultOpen={scenariosOpen}
          collapsed={hasRecording}
        />

        <StepCard id="step-1" step={1} title={t("step.recording")} done={hasRecording}>
          <UploadPanel
            onUploaded={(r) => { setUpload(r); setAudioPath(r.audio_path); setManifest(null); setLiveDuration(null); }}
            onEvidence={(m) => { setManifest(m); setUpload(null); setLiveDuration(null); }}
            onFileSelected={(f) => { setLocalFile(f); setLiveDuration(null); }}
            consent={consent}
            onConsentChange={setConsent}
            disabled={running}
          />
          <div className="mt-3">
            <LiveRecordPanel
              consent={consent}
              disabled={running}
              onCaptured={(take) => {
                setUpload(take);
                setAudioPath(take.audio_path);
                setManifest(null);
                setLocalFile(null);
                setLiveDuration(take.duration_s);
              }}
            />
          </div>
        </StepCard>

        <StepCard id="step-2" step={2} title={t("step.claim")} done={claimDone}>
          <ClaimStep
            zone={zone}
            onZoneChange={setZone}
            startUtc={claimStartUtc}
            endUtc={claimEndUtc}
            onStartChange={setClaimStartUtc}
            onEndChange={setClaimEndUtc}
            noClaim={noClaim}
            onNoClaimChange={setNoClaim}
            durationS={durationS}
            disabled={running}
          />
        </StepCard>

        <StepCard id="step-3" step={3} title={t("step.reference")} done={referenceSource !== ""}>
          <ReferenceStep
            sessions={sessions}
            value={referenceSource}
            onChange={setReferenceSource}
            scenarioLabel={scenarioTitle}
            disabled={running}
          />
        </StepCard>

        <StepCard id="step-4" step={4} title={t("step.run")} done={Boolean(result)}>
          <RunStep
            fileLabel={fileName}
            claimLabel={claimLabel}
            referenceLabel={referenceSource || null}
            missing={missing}
            running={running}
            locked={running}
            onRun={() => void run()}
          />
          {error && <div role="alert" className="mt-3 text-sm text-bad">{error}</div>}
        </StepCard>
      </div>

      {/* Right: what the recording looks like, and what came out of it. */}
      <div className="space-y-4">
        {running && <ExaminationProgress job={job} startedAt={startedAt} />}

        {(result || jobFailed) && (
          <ResultCard
            status={result?.status ?? "TECHNICAL_FAILURE"}
            reasonCodes={result?.reason_codes ?? []}
            intervalUtc={result?.candidate_interval_utc ?? null}
            uncertaintyMs={result?.timestamp_uncertainty_ms ?? null}
            uncertaintyStatus={result?.uncertainty_status ?? "uncalibrated"}
            early={early || jobFailed}
            onOpen={openResult}
          />
        )}

        {!hasRecording && !result && (
          <Card title={t("step.recording")}>
            <p className="text-sm leading-relaxed text-muted">{t("examine.preview.empty")}</p>
          </Card>
        )}

        {(localUrl || realId) && (
          <WaveformPlayer src={localUrl ?? audioUrl(realId as string)} />
        )}

        {realId && (quality || extraction) && (
          <SpectrogramPlot id={realId} extraction={extraction} />
        )}

        {realId && quality && (
          <QualityCard quality={quality} kind={resultKind ?? "measured"} />
        )}

        {runState && (
          <details className="rounded border border-border bg-panel">
            <summary className="min-h-[40px] cursor-pointer select-none px-4 py-3 text-sm font-semibold text-text focus-ring">
              {t("examine.technical")}
            </summary>
            <div className="border-t border-border p-3">
              <StateTimeline run={runState} />
            </div>
          </details>
        )}

      </div>
    </div>
  );
}
