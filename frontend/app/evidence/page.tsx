"use client";
// Evidence page: stored recordings, their hashes and an on-demand integrity check.
import { useCallback, useEffect, useMemo, useState } from "react";
import { listEvidence, verifyEvidence, ApiError } from "@/lib/api";
import type { EvidenceManifest } from "@/lib/schemas";
import { useT } from "@/lib/i18n";
import { formatKathmandu, formatUtc } from "@/lib/format";
import { DataKindBadge } from "@/components/DataKindBadge";
import { EmptyState } from "@/components/EmptyState";
import { ErrorState } from "@/components/ErrorState";
import { SkeletonCard } from "@/components/Skeleton";

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} kB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

const STATUS_LABEL: Record<string, string> = {
  stored: "Stored",
  ingested: "Stored",
  verified: "Verified",
  mismatch: "Hash mismatch",
  quarantined: "Quarantined",
  missing: "Missing",
};

function humanStatus(status: string): string {
  return STATUS_LABEL[status] ?? status.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
}

const STATUS_STYLE: Record<string, string> = {
  stored: "border-info bg-info-soft text-info",
  ingested: "border-info bg-info-soft text-info",
  verified: "border-ok bg-ok-soft text-ok",
  mismatch: "border-bad bg-bad-soft text-bad",
  quarantined: "border-bad bg-bad-soft text-bad",
};

type Check = { state: "checking" | "ok" | "mismatch"; at: string };

function nptClock(iso: string): string {
  return new Date(iso).toLocaleTimeString("en-GB", { timeZone: "Asia/Kathmandu", hour12: false });
}

export default function EvidencePage(): JSX.Element {
  const { t } = useT();
  const [rows, setRows] = useState<EvidenceManifest[] | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [checks, setChecks] = useState<Record<string, Check>>({});
  const [query, setQuery] = useState("");

  const load = useCallback((signal?: AbortSignal) => {
    setError(null);
    listEvidence(50, 0, signal)
      .then((items) => { if (!signal?.aborted) setRows(items); })
      .catch((e: unknown) => {
        if (!signal?.aborted) setError(e instanceof ApiError ? e : "failed to load evidence");
      });
  }, []);

  useEffect(() => {
    const ctrl = new AbortController();
    load(ctrl.signal);
    return () => ctrl.abort();
  }, [load]);

  const verify = (id: string): void => {
    setChecks((prev) => ({ ...prev, [id]: { state: "checking", at: new Date().toISOString() } }));
    verifyEvidence(id)
      .then((result) =>
        setChecks((prev) => ({ ...prev, [id]: { state: result.ok ? "ok" : "mismatch", at: new Date().toISOString() } })),
      )
      .catch(() =>
        setChecks((prev) => ({ ...prev, [id]: { state: "mismatch", at: new Date().toISOString() } })),
      );
  };

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!rows) return null;
    if (!q) return rows;
    return rows.filter(
      (r) => r.evidence_id.toLowerCase().includes(q) || r.original_filename.toLowerCase().includes(q),
    );
  }, [rows, query]);

  if (error) return <ErrorState error={error} onRetry={() => load()} />;
  if (!rows || !filtered) return <SkeletonCard />;

  return (
    <div className="space-y-4">
      <header>
        <h1 className="text-2xl font-semibold text-text">{t("evidence.title")}</h1>
        <p className="text-sm text-muted">{t("evidence.subtitle")}</p>
      </header>

      {rows.length === 0 ? (
        <EmptyState
          title={t("empty.noEvidence")}
          action={{ label: t("empty.goExamine"), href: "/examine" }}
        >
          {t("empty.noEvidence.body")}
        </EmptyState>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-3">
            <label className="sr-only" htmlFor="evidence-filter">{t("evidence.filter")}</label>
            <input
              id="evidence-filter"
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={t("evidence.filter")}
              className="min-h-[40px] w-full max-w-sm rounded border border-input bg-panel px-3 text-sm text-text focus-ring"
            />
            <span className="font-mono text-xs tabular-nums text-muted" data-testid="evidence-count">
              {filtered.length} / {rows.length} {t("evidence.count")}
            </span>
          </div>

          {filtered.length === 0 ? (
            <EmptyState title={t("evidence.filterEmpty")} />
          ) : (
            <>
              {/* Phone stacked cards */}
              <ul className="space-y-2 sm:hidden">
                {filtered.map((row) => {
                  const check = checks[row.evidence_id];
                  return (
                    <li key={row.evidence_id} className="space-y-2 rounded-lg border border-border bg-panel p-3 text-sm">
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="truncate font-medium text-text">{row.original_filename}</div>
                          <div className="font-mono text-xs text-muted">{row.evidence_id}</div>
                        </div>
                        <DataKindBadge kind={row.data_kind} />
                      </div>
                      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted">
                        <span>{formatBytes(row.size_bytes)} · {row.duration_s ? `${row.duration_s.toFixed(1)} s` : "—"}</span>
                        <span
                          className={`inline-flex items-center rounded-full border px-2 py-0.5 text-xs ${
                            STATUS_STYLE[row.status] ?? "border-border bg-panel-2 text-muted"
                          }`}
                        >
                          {humanStatus(row.status)}
                        </span>
                      </div>
                      <div className="text-xs text-muted">
                        <div>{formatKathmandu(row.intake_utc)}</div>
                        <div className="font-mono">{formatUtc(row.intake_utc)}</div>
                      </div>
                      <div className="pt-1">
                        {check?.state === "ok" ? (
                          <span className="inline-flex items-center gap-1 text-xs font-semibold text-ok">
                            {t("evidence.verified")} · {nptClock(check.at)} NPT
                          </span>
                        ) : check?.state === "mismatch" ? (
                          <div className="text-xs text-bad">
                            <span className="font-semibold">{t("evidence.mismatch")}</span>
                            <div className="leading-snug text-muted">{t("evidence.mismatchHint")}</div>
                          </div>
                        ) : (
                          <button
                            type="button"
                            onClick={() => verify(row.evidence_id)}
                            disabled={check?.state === "checking"}
                            className="min-h-[44px] w-full rounded border border-input px-3 text-sm hover:border-accent focus-ring disabled:opacity-60"
                          >
                            {check?.state === "checking" ? t("evidence.checking") : t("evidence.verify")}
                          </button>
                        )}
                      </div>
                    </li>
                  );
                })}
              </ul>

              {/* Tablet / desktop table */}
              <div className="hidden overflow-x-auto rounded-lg border border-border sm:block">
                <table className="w-full text-sm">
                <thead className="bg-panel text-left text-xs uppercase tracking-wide text-muted">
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
                  {filtered.map((row) => {
                    const check = checks[row.evidence_id];
                    return (
                      <tr key={row.evidence_id} className="border-t border-border align-top">
                        <td className="px-3 py-2 font-mono text-xs">{row.evidence_id}</td>
                        <td className="px-3 py-2">
                          <div className="flex items-center gap-2">
                            <span className="truncate">{row.original_filename}</span>
                            <DataKindBadge kind={row.data_kind} />
                          </div>
                          <div className="font-mono text-xs text-muted" title={row.sha256}>
                            sha256 {row.sha256.slice(0, 16)}…
                          </div>
                        </td>
                        <td className="px-3 py-2">{formatBytes(row.size_bytes)}</td>
                        <td className="px-3 py-2">{row.duration_s ? `${row.duration_s.toFixed(1)} s` : "—"}</td>
                        <td className="px-3 py-2">
                          <div className="text-xs">{formatKathmandu(row.intake_utc)}</div>
                          <div className="font-mono text-xs text-muted">{formatUtc(row.intake_utc)}</div>
                        </td>
                        <td className="px-3 py-2">
                          <span
                            className={`inline-flex items-center rounded-full border px-2 py-0.5 text-xs ${
                              STATUS_STYLE[row.status] ?? "border-border bg-panel-2 text-muted"
                            }`}
                          >
                            {humanStatus(row.status)}
                          </span>
                        </td>
                        <td className="px-3 py-2 text-right">
                          {check?.state === "ok" ? (
                            <span className="inline-flex items-center gap-1 text-xs font-semibold text-ok">
                              <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
                                <path d="M3 8.5 6.3 12 13 4.5" />
                              </svg>
                              {t("evidence.verified")} · {nptClock(check.at)} NPT
                            </span>
                          ) : check?.state === "mismatch" ? (
                            <div className="text-xs text-bad">
                              <span className="font-semibold">{t("evidence.mismatch")}</span>
                              <div className="max-w-[16rem] leading-snug text-muted">{t("evidence.mismatchHint")}</div>
                            </div>
                          ) : (
                            <button
                              type="button"
                              onClick={() => verify(row.evidence_id)}
                              disabled={check?.state === "checking"}
                              className="min-h-[40px] rounded border border-input px-3 text-sm hover:border-accent focus-ring disabled:opacity-60"
                            >
                              {check?.state === "checking" ? t("evidence.checking") : t("evidence.verify")}
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              </div>
            </>
          )}
        </>
      )}

      <p className="text-xs text-muted">{t("evidence.hashNote")}</p>
    </div>
  );
}
