"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { getEdits, getFinal, getJob, getMatch, getQuality, getTrace, tryGet, ApiError } from "@/lib/api";
import type {
  EditResult, ExtractionResult, FinalResult, JobStatus, MatchResult, QualityResult,
} from "@/lib/schemas";

const IDS_KEY = "samay.analyses";
const MAX_IDS = 10;

export function readRecentIds(): string[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(IDS_KEY);
    const arr: unknown = raw ? JSON.parse(raw) : [];
    return Array.isArray(arr) ? arr.filter((x): x is string => typeof x === "string").slice(0, MAX_IDS) : [];
  } catch {
    return [];
  }
}

function rememberId(id: string): void {
  if (typeof window === "undefined" || !id) return;
  const next = [id, ...readRecentIds().filter((x) => x !== id)].slice(0, MAX_IDS);
  window.localStorage.setItem(IDS_KEY, JSON.stringify(next));
}

function urlId(): string | null {
  if (typeof window === "undefined") return null;
  return new URLSearchParams(window.location.search).get("a");
}

export interface UseAnalysis {
  analysisId: string | null;
  setAnalysisId: (id: string) => void;
  final: FinalResult | null;
  quality: QualityResult | null;
  extraction: ExtractionResult | null;
  match: MatchResult | null;
  edits: EditResult | null;
  job: JobStatus | null;
  loading: boolean;
  error: string | null;
  refetch: () => void;
}

export function useAnalysis(): UseAnalysis {
  const [analysisId, setAnalysisIdState] = useState<string | null>(null);
  const [final, setFinal] = useState<FinalResult | null>(null);
  const [quality, setQuality] = useState<QualityResult | null>(null);
  const [extraction, setExtraction] = useState<ExtractionResult | null>(null);
  const [match, setMatch] = useState<MatchResult | null>(null);
  const [edits, setEdits] = useState<EditResult | null>(null);
  const [job, setJob] = useState<JobStatus | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Every mounted hook (shell and page) follows the same case, so choosing a
  // case on the overview also updates the top bar and the case strip.
  useEffect(() => {
    const sync = (): void => setAnalysisIdState(urlId() ?? readRecentIds()[0] ?? null);
    sync();
    window.addEventListener("samay-analysis", sync);
    window.addEventListener("popstate", sync);
    return () => {
      window.removeEventListener("samay-analysis", sync);
      window.removeEventListener("popstate", sync);
    };
  }, []);

  const setAnalysisId = useCallback((id: string): void => {
    rememberId(id);
    if (typeof window !== "undefined") {
      const u = new URL(window.location.href);
      u.searchParams.set("a", id);
      window.history.replaceState(null, "", u.toString());
      window.dispatchEvent(new Event("samay-analysis"));
    }
    setAnalysisIdState(id);
  }, []);

  const refetch = useCallback((): void => setTick((t) => t + 1), []);

  useEffect(() => {
    if (!analysisId) return;
    rememberId(analysisId);
    const ctrl = new AbortController();
    let cancelled = false;
    setLoading(true);
    setError(null);
    const load = async (): Promise<void> => {
      try {
        const [f, q, x, m, e, j] = await Promise.all([
          tryGet(() => getFinal(analysisId, ctrl.signal)),
          tryGet(() => getQuality(analysisId, ctrl.signal)),
          tryGet(() => getTrace(analysisId, ctrl.signal)),
          tryGet(() => getMatch(analysisId, ctrl.signal)),
          tryGet(() => getEdits(analysisId, ctrl.signal)),
          tryGet(() => getJob(analysisId, ctrl.signal)),
        ]);
        if (cancelled) return;
        setFinal(f); setQuality(q); setExtraction(x); setMatch(m); setEdits(e); setJob(j);
        if (j !== null && (j.state === "pending" || j.state === "running")) {
          timer.current = setTimeout(() => setTick((t) => t + 1), 1500);
        }
      } catch (err) {
        if (!cancelled) setError(err instanceof ApiError ? `${err.code}: ${err.message}` : "Unexpected error");
      } finally {
        if (!cancelled) setLoading(false);
      }
    };
    void load();
    return () => {
      cancelled = true;
      ctrl.abort();
      if (timer.current) clearTimeout(timer.current);
    };
  }, [analysisId, tick]);

  return { analysisId, setAnalysisId, final, quality, extraction, match, edits, job, loading, error, refetch };
}
