"use client";
// Evidence page: stored recordings, their hashes and an on-demand integrity check.
import { useCallback, useEffect, useState } from "react";
import { listEvidence, verifyEvidence, ApiError } from "@/lib/api";
import type { EvidenceManifest } from "@/lib/schemas";
import { useT } from "@/lib/i18n";
import { DataKindBadge } from "@/components/DataKindBadge";
import { EmptyState } from "@/components/EmptyState";
import { ErrorState } from "@/components/ErrorState";
import { SkeletonCard } from "@/components/Skeleton";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} kB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function kathmandu(iso: string | null): string {
  if (!iso) return "—";
  const date = new Date(iso);
  return `${date.toISOString().slice(0, 19).replace("T", " ")} / ${date.toLocaleTimeString("en-GB", {
    timeZone: "Asia/Kathmandu", hour12: false,
  })}`;
}

export default function EvidencePage(): JSX.Element {
  const { t } = useT();
  const [rows, setRows] = useState<EvidenceManifest[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [checks, setChecks] = useState<Record<string, "ok" | "mismatch" | "pending">>({});

  const load = useCallback((signal?: AbortSignal) => {
    setError(null);
    listEvidence(50, 0, signal)
      .then((items) => { if (!signal?.aborted) setRows(items); })
      .catch((e: unknown) => {
        if (!signal?.aborted) setError(e instanceof ApiError ? e.message : "failed to load evidence");
      });
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    load(ctrl.signal);
    return () => ctrl.abort();
  }, [load]);

  const verify = (id: string): void => {
    setChecks((prev) => ({ ...prev, [id]: "pending" }));
    verifyEvidence(id)
      .then((result) => setChecks((prev) => ({ ...prev, [id]: result.ok ? "ok" : "mismatch" })))
      .catch(() => setChecks((prev) => ({ ...prev, [id]: "mismatch" })));
  };

  if (error) return <ErrorState message={error} onRetry={() => load()} />;
  if (!rows) return <SkeletonCard />;

  return (
    <div className="space-y-4">
      <header>
        <h1 className="text-xl font-semibold tracking-tight">{t("evidence.title")}</h1>
        <p className="text-sm text-muted">{t("evidence.subtitle")}</p>
      </header>

      {rows.length === 0 ? (
        <EmptyState title={t("evidence.empty")}>{t("evidence.hashNote")}</EmptyState>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-border">
          <table className="w-full text-sm">
            <thead className="bg-panel/60 text-left text-[11px] uppercase tracking-wide text-muted">
              <tr>
                <th className="px-3 py-2">{t("evidence.id")}</th>
                <th className="px-3 py-2">{t("evidence.name")}</th>
                <th className="px-3 py-2">{t("evidence.size")}</th>
                <th className="px-3 py-2">{t("evidence.duration")}</th>
                <th className="px-3 py-2">{t("evidence.intake")}</th>
                <th className="px-3 py-2">{t("evidence.status")}</th>
                <th className="px-3 py-2" />
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.evidence_id} className="border-t border-border/60">
                  <td className="px-3 py-2 font-mono text-xs">{row.evidence_id}</td>
                  <td className="px-3 py-2">
                    <div className="flex items-center gap-2">
                      <span className="truncate">{row.original_filename}</span>
                      <DataKindBadge kind={row.data_kind} />
                    </div>
                    <div className="font-mono text-[10px] text-muted">sha256 {row.sha256.slice(0, 16)}…</div>
                  </td>
                  <td className="px-3 py-2">{formatBytes(row.size_bytes)}</td>
                  <td className="px-3 py-2">{row.duration_s ? `${row.duration_s.toFixed(1)} s` : "—"}</td>
                  <td className="px-3 py-2 text-xs">{kathmandu(row.intake_utc)}</td>
                  <td className="px-3 py-2 text-xs uppercase">{row.status}</td>
                  <td className="px-3 py-2 text-right">
                    <button
                      type="button"
                      onClick={() => verify(row.evidence_id)}
                      className="rounded border border-border px-2 py-1 text-xs hover:border-accent/60"
                    >
                      {checks[row.evidence_id] === "ok" ? t("evidence.verified")
                        : checks[row.evidence_id] === "mismatch" ? t("evidence.mismatch")
                        : t("evidence.verify")}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <p className="text-xs text-muted">{t("evidence.hashNote")}</p>
    </div>
  );
}
