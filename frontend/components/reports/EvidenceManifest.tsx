"use client";
import { useState } from "react";
import type {
  EditResult, ExtractionResult, FinalResult, MatchResult, QualityResult, ReferenceResult,
} from "@/lib/schemas";
import { Card } from "@/components/Card";
import { DataKindBadge } from "@/components/DataKindBadge";
import { useReportT } from "@/lib/i18n_science";
import { fmtBytes } from "@/lib/format";

export interface ReportArtifacts {
  final: FinalResult;
  quality: QualityResult | null;
  extraction: ExtractionResult | null;
  match: MatchResult | null;
  edits: EditResult | null;
  reference: ReferenceResult | null;
}

interface Row {
  name: string;
  sha256: string | null;
  configHash: string | null;
  bytes: number | null;
}

function jsonBytes(value: unknown): number | null {
  if (value === null || value === undefined) return null;
  try {
    const text = JSON.stringify(value);
    return typeof Blob !== "undefined" ? new Blob([text]).size : text.length;
  } catch {
    return null;
  }
}

async function copyText(text: string): Promise<boolean> {
  try {
    if (typeof navigator !== "undefined" && navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    /* fall through to the legacy path */
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}

function downloadJson(filename: string, payload: unknown): void {
  const text = JSON.stringify(payload, null, 2);
  let url: string;
  let revoke = false;
  if (typeof Blob !== "undefined" && typeof URL !== "undefined" && typeof URL.createObjectURL === "function") {
    url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
    revoke = true;
  } else {
    url = `data:application/json;charset=utf-8,${encodeURIComponent(text)}`;
  }
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  if (revoke) URL.revokeObjectURL(url);
}

export function EvidenceManifest({
  final, quality, extraction, match, edits, reference,
}: ReportArtifacts): JSX.Element {
  const { t } = useReportT();
  const [copied, setCopied] = useState(false);

  const rows: Row[] = [
    {
      name: t("report.evidenceHash"),
      sha256: extraction?.audio.source_sha256 ?? null,
      configHash: null,
      bytes: null,
    },
    { name: "final", sha256: null, configHash: final.config_hash || null, bytes: jsonBytes(final) },
    { name: "quality", sha256: null, configHash: quality?.config_hash ?? null, bytes: jsonBytes(quality) },
    { name: "extraction", sha256: null, configHash: extraction?.config_hash ?? null, bytes: jsonBytes(extraction) },
    { name: "match", sha256: null, configHash: match?.config_hash ?? null, bytes: jsonBytes(match) },
    { name: "edits", sha256: null, configHash: edits?.config_hash ?? null, bytes: jsonBytes(edits) },
    { name: "reference", sha256: null, configHash: reference?.config_hash ?? null, bytes: jsonBytes(reference) },
  ];

  const hashText = rows
    .map((r) => {
      const hash = r.sha256 ?? r.configHash;
      return hash ? `${r.name}: ${hash}` : null;
    })
    .filter((line): line is string => line !== null)
    .join("\n");

  const onCopy = async (): Promise<void> => {
    const ok = await copyText(hashText);
    if (ok) {
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };

  const onDownload = (): void => {
    downloadJson(`${final.analysis_id}-results.json`, {
      analysis_id: final.analysis_id,
      evidence_id: final.evidence_id,
      bundled_utc: new Date().toISOString(),
      algorithm_version: final.algorithm_version,
      final, quality, extraction, match, edits, reference,
    });
  };

  return (
    <div className="no-print" data-testid="evidence-manifest">
      <Card
        title={t("report.manifest")}
        accent="info"
        right={<DataKindBadge kind={final.data_provenance.audio} />}
      >
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-[10px] uppercase tracking-[0.12em] text-muted">
                <th className="py-2 pr-3">{t("report.artifact")}</th>
                <th className="py-2 pr-3">{t("report.sha256")}</th>
                <th className="py-2 pr-3">{t("report.configHashCol")}</th>
                <th className="py-2 text-right">{t("report.size")}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {rows.map((r) => (
                <tr key={r.name} className="hover:bg-panel-2/50">
                  <td className="py-2 pr-3 text-xs text-text">{r.name}</td>
                  <td className="py-2 pr-3">
                    <span className="block max-w-[16rem] truncate font-mono text-[11px] text-muted" title={r.sha256 ?? ""}>
                      {r.sha256 ?? "—"}
                    </span>
                  </td>
                  <td className="py-2 pr-3">
                    <span className="block max-w-[16rem] truncate font-mono text-[11px] text-muted" title={r.configHash ?? ""}>
                      {r.configHash ?? "—"}
                    </span>
                  </td>
                  <td className="py-2 text-right font-mono text-xs tabular-nums">{fmtBytes(r.bytes)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-2">
          <button
            type="button"
            data-testid="copy-hashes"
            onClick={() => void onCopy()}
            className="rounded-lg border border-border px-3 py-1.5 text-xs text-muted transition-colors hover:border-accent hover:text-text focus-ring"
          >
            {t("report.copyHashes")}
          </button>
          {copied && (
            <span data-testid="copied-badge" className="rounded-full border border-ok/50 bg-ok/10 px-2 py-0.5 text-[11px] text-ok">
              {t("report.copied")}
            </span>
          )}
          <button
            type="button"
            data-testid="download-json"
            onClick={onDownload}
            className="rounded-lg border border-accent/60 bg-accent/10 px-3 py-1.5 text-xs font-semibold text-accent transition-colors hover:bg-accent/20 focus-ring"
          >
            {t("report.downloadJson")}
          </button>
          <button
            type="button"
            data-testid="print-report"
            onClick={() => window.print()}
            className="rounded-lg bg-accent px-3 py-1.5 text-xs font-semibold text-bg transition-opacity hover:opacity-90 focus-ring"
          >
            {t("report.print")}
          </button>
        </div>
      </Card>
    </div>
  );
}
