"use client";
import { useState } from "react";
import { API_BASE } from "@/lib/api";
import { Card } from "@/components/Card";
import { useT } from "@/lib/i18n";

type HybridAssessment =
  | "LOW_SYNTHETIC_RISK"
  | "ELEVATED_SYNTHETIC_RISK"
  | "HIGH_SYNTHETIC_RISK"
  | "INCONCLUSIVE";

interface StreamEvidence {
  stream_name: string;
  applicable: boolean;
  score: number | null;
  confidence: number;
  weight_hint: number;
  abstention_reason: string | null;
  features: Record<string, number | null>;
  explanations: string[];
}

interface HybridDetectionResult {
  evidence_id: string | null;
  assessment: HybridAssessment;
  fused_score: number | null;
  confidence: number;
  inter_stream_agreement: number;
  active_streams: string[];
  abstained_streams: string[];
  stream_weights: Record<string, number>;
  inconclusive_reasons: string[];
  streams: StreamEvidence[];
  advisory_only: boolean;
  disclaimer: string;
}

const STREAM_LABELS: Record<string, { title: string; subtitle: string }> = {
  enf: { title: "Pillar 1 · ENF stream", subtitle: "27-feature distributional, derivative & phase coherence" },
  hf_residual: { title: "Pillar 2 · HF residual", subtitle: "Anti-spectral-bias (>4 kHz) & LF/HF JS divergence" },
  ssl_speech: { title: "Pillar 3 · SSL / spectro-temporal", subtitle: "Log-mel modulation & vocoder artifact cues" },
  prosodic: { title: "Pillar 4 · Biological / prosodic", subtitle: "Jitter, shimmer, HNR & formant dynamics" },
};

// Status meaning comes from the shared tokens: ok, warn, bad, slate (info).
const ASSESSMENT_STYLE: Record<HybridAssessment, string> = {
  LOW_SYNTHETIC_RISK: "border-ok bg-ok-soft text-ok",
  ELEVATED_SYNTHETIC_RISK: "border-warn bg-warn-soft text-warn",
  HIGH_SYNTHETIC_RISK: "border-bad bg-bad-soft text-bad",
  INCONCLUSIVE: "border-info bg-info-soft text-info",
};

const ASSESSMENT_KEY = {
  LOW_SYNTHETIC_RISK: "hybrid.assessment.LOW",
  ELEVATED_SYNTHETIC_RISK: "hybrid.assessment.ELEVATED",
  HIGH_SYNTHETIC_RISK: "hybrid.assessment.HIGH",
  INCONCLUSIVE: "hybrid.assessment.INCONCLUSIVE",
} as const;

export function HybridDetectionPanel(): JSX.Element {
  const { t } = useT();
  const [file, setFile] = useState<File | null>(null);
  const [referenceAvailable, setReferenceAvailable] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<HybridDetectionResult | null>(null);

  async function handleAnalyze(): Promise<void> {
    if (!file) return;
    setLoading(true);
    setError(null);
    try {
      const form = new FormData();
      form.append("file", file);
      const url = `${API_BASE}/api/science/hybrid-analyze?reference_available=${referenceAvailable ? "true" : "false"}`;
      const res = await fetch(url, { method: "POST", body: form });
      if (!res.ok) {
        const text = await res.text();
        throw new Error(text || `HTTP ${res.status}`);
      }
      const data = (await res.json()) as HybridDetectionResult;
      setResult(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : t("hybrid.failed"));
    } finally {
      setLoading(false);
    }
  }

  return (
    <Card
      title={t("hybrid.title")}
      accent="info"
      right={
        result ? (
          <span
            className={`rounded-full border px-2.5 py-1 text-xs font-semibold ${ASSESSMENT_STYLE[result.assessment]}`}
          >
            {t(ASSESSMENT_KEY[result.assessment])}
          </span>
        ) : undefined
      }
    >
      <div className="space-y-4">
        <div className="flex flex-wrap items-center gap-3">
          <label className="sr-only" htmlFor="hybrid-file">{t("hybrid.file")}</label>
          <input
            id="hybrid-file"
            type="file"
            accept=".wav,.flac,audio/*"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="min-h-[40px] rounded text-sm text-muted file:mr-3 file:min-h-[40px] file:rounded file:border file:border-input file:bg-panel-2 file:px-3 file:text-sm file:font-medium file:text-text hover:file:border-accent focus-ring"
          />
          <label className="flex items-center gap-1.5 text-xs text-muted">
            <input
              type="checkbox"
              checked={referenceAvailable}
              onChange={(e) => setReferenceAvailable(e.target.checked)}
              className="h-4 w-4 accent-accent focus-ring"
            />
            {t("hybrid.reference")}
          </label>
          <button
            type="button"
            disabled={!file || loading}
            onClick={() => void handleAnalyze()}
            className="min-h-[44px] w-full rounded border border-accent bg-accent px-4 text-sm font-semibold text-bg transition-colors hover:bg-accent-hover focus-ring disabled:cursor-not-allowed disabled:opacity-40 sm:w-auto"
          >
            {loading ? t("hybrid.running") : t("hybrid.run")}
          </button>
        </div>

        {error && (
          <div role="alert" className="border border-bad bg-bad-soft px-3 py-2 text-sm text-bad">
            {error}
          </div>
        )}

        {result && (
          <div className="space-y-4">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div className="rounded border border-border bg-panel-2 p-3">
                <div className="text-xs text-muted">{t("hybrid.fused")}</div>
                <div className="mt-1 font-mono text-lg font-semibold text-text">
                  {result.fused_score !== null ? `${(result.fused_score * 100).toFixed(1)}%` : "—"}
                </div>
              </div>
              <div className="rounded border border-border bg-panel-2 p-3">
                <div className="text-xs text-muted">{t("hybrid.confidence")}</div>
                <div className="mt-1 font-mono text-lg font-semibold text-text">
                  {(result.confidence * 100).toFixed(1)}%
                </div>
              </div>
              <div className="rounded border border-border bg-panel-2 p-3">
                <div className="text-xs text-muted">{t("hybrid.agreement")}</div>
                <div className="mt-1 font-mono text-lg font-semibold text-text">
                  {(result.inter_stream_agreement * 100).toFixed(1)}%
                </div>
              </div>
            </div>

            {result.inconclusive_reasons.length > 0 && (
              <div className="border border-warn bg-warn-soft px-3 py-2 text-sm text-warn">
                <span className="font-semibold">{t("hybrid.inconclusive")}:</span>{" "}
                {result.inconclusive_reasons.join(" ")}
              </div>
            )}

            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              {result.streams.map((s) => {
                const meta = STREAM_LABELS[s.stream_name] ?? { title: s.stream_name, subtitle: "" };
                const weight = result.stream_weights[s.stream_name];
                return (
                  <Card key={s.stream_name} bare className="!p-3">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="text-sm font-semibold text-text">{meta.title}</div>
                        <div className="text-xs text-muted">{meta.subtitle}</div>
                      </div>
                      <span
                        className={`shrink-0 rounded-full px-2 py-0.5 text-xs font-medium ${
                          s.applicable ? "bg-accent-soft text-accent" : "bg-info-soft text-info"
                        }`}
                      >
                        {s.applicable ? t("hybrid.active") : t("hybrid.abstained")}
                      </span>
                    </div>

                    {s.applicable && s.score !== null ? (
                      <div className="mt-2 space-y-2">
                        <div className="h-1.5 w-full overflow-hidden rounded-full bg-panel-2">
                          <div
                            className="h-full bg-accent transition-all"
                            style={{ width: `${Math.round(s.score * 100)}%` }}
                          />
                        </div>
                        <div className="flex justify-between font-mono text-xs text-muted">
                          <span>{t("hybrid.score")}: {(s.score * 100).toFixed(1)}%</span>
                          <span>{t("hybrid.conf")}: {(s.confidence * 100).toFixed(0)}%</span>
                          <span>
                            {t("hybrid.weight")}: {weight !== undefined ? `${(weight * 100).toFixed(0)}%` : "—"}
                          </span>
                        </div>
                      </div>
                    ) : (
                      <div className="mt-2 text-xs text-muted">
                        {s.abstention_reason ?? t("hybrid.abstainedFallback")}
                      </div>
                    )}

                    {s.explanations.length > 0 && (
                      <ul className="mt-2 list-disc space-y-0.5 pl-4 text-xs text-muted">
                        {s.explanations.map((ex, i) => (
                          <li key={i}>{ex}</li>
                        ))}
                      </ul>
                    )}
                  </Card>
                );
              })}
            </div>

            <p className="text-[13px] leading-relaxed text-muted">{result.disclaimer}</p>
          </div>
        )}
      </div>
    </Card>
  );
}
