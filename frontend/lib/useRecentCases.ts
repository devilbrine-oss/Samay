"use client";
import { useCallback, useEffect, useState } from "react";
import { getFinal, listEvidence, tryGet } from "@/lib/api";
import { readRecentIds } from "@/lib/useAnalysis";
import type { FinalResult } from "@/lib/schemas";

export interface RecentCase {
  id: string;
  final: FinalResult | null;
  filename: string | null;
}

// The last ten analyses, joined with their evidence filenames. Read-only; it
// never changes the current case.
export function useRecentCases(enabled = true): {
  rows: RecentCase[];
  loading: boolean;
  reload: () => void;
} {
  const [rows, setRows] = useState<RecentCase[]>([]);
  const [loading, setLoading] = useState(false);
  const [tick, setTick] = useState(0);

  const reload = useCallback((): void => setTick((t) => t + 1), []);

  useEffect(() => {
    if (!enabled) return;
    const ids = readRecentIds();
    if (ids.length === 0) {
      setRows([]);
      return;
    }
    let cancelled = false;
    setLoading(true);
    void (async () => {
      try {
        const [evidence, finals] = await Promise.all([
          tryGet(() => listEvidence(50)),
          Promise.all(ids.map((id) => tryGet(() => getFinal(id)))),
        ]);
        if (cancelled) return;
        const names = new Map<string, string>();
        for (const item of evidence ?? []) names.set(item.evidence_id, item.original_filename);
        setRows(ids.map((id, i) => {
          const final = finals[i];
          return { id, final, filename: final ? names.get(final.evidence_id) ?? null : null };
        }));
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [enabled, tick]);

  return { rows, loading, reload };
}
