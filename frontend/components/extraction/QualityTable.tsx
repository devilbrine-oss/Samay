import type { ExtractionResult, QualityResult } from "@/lib/schemas";
import { Card } from "@/components/Card";
import { DataKindBadge } from "@/components/DataKindBadge";
import { fmtHz, fmtNullable, fmtPpm } from "@/lib/format";
import { VIZ } from "@/lib/viz";

const CLASS_STYLE: Record<QualityResult["quality_class"], string> = {
  usable: "border border-ok/60 bg-ok/10 text-ok",
  weak: "border border-warn/60 bg-warn/10 text-warn",
  unusable: "border border-bad/60 bg-bad/10 text-bad",
};

function pct(x: number): string {
  return `${(x * 100).toFixed(1)}%`;
}

export function QualityTable({
  quality,
  extraction,
}: {
  quality: QualityResult;
  extraction: ExtractionResult;
}): JSX.Element {
  const ml = quality.ml_quality;
  const weights = Object.entries(extraction.fusion_weights).sort(([a], [b]) => Number(a) - Number(b));

  return (
    <div className="space-y-4">
      <Card
        title="Harmonic quality"
        accent="info"
        right={<DataKindBadge kind={extraction.audio.data_kind} />}
      >
        <div className="overflow-x-auto">
          <table className="w-full text-sm" data-testid="quality-table">
            <thead>
              <tr className="text-left text-[11px] uppercase tracking-wide text-muted">
                <th className="py-2 pr-3">k</th>
                <th className="py-2 pr-3">Nominal centre</th>
                <th className="py-2 pr-3 text-right" title="p10 SNR shown on hover">Median SNR</th>
                <th className="py-2 pr-3 text-right">Peak sharpness</th>
                <th className="py-2 pr-3 text-right">Valid</th>
                <th className="py-2 pr-3 text-right">Continuity</th>
                <th className="py-2 pr-3 text-right">σ f₀</th>
                <th className="py-2 text-center">Usable</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-border">
              {quality.harmonic_quality.map((h) => (
                <tr key={h.harmonic} className="hover:bg-panel-2/50">
                  <td className="py-2 pr-3 font-mono text-accent">k={h.harmonic}</td>
                  <td className="py-2 pr-3 font-mono tabular-nums">{fmtHz(h.nominal_centre_hz, 1)}</td>
                  <td
                    className="py-2 pr-3 text-right font-mono tabular-nums"
                    title={`p10 SNR: ${fmtNullable(h.snr_db_p10, 1)} dB`}
                  >
                    {fmtNullable(h.snr_db_median, 1)} dB
                  </td>
                  <td className="py-2 pr-3 text-right font-mono tabular-nums">{fmtNullable(h.peak_sharpness_median, 3)}</td>
                  <td className="py-2 pr-3 text-right font-mono tabular-nums">{pct(h.valid_fraction)}</td>
                  <td className="py-2 pr-3 text-right font-mono tabular-nums">{pct(h.tracking_continuity)}</td>
                  <td className="py-2 pr-3 text-right font-mono tabular-nums">
                    {h.freq0_std_hz === null ? "—" : `${(h.freq0_std_hz * 1000).toFixed(2)} mHz`}
                  </td>
                  <td className="py-2 text-center">
                    <span className={h.usable ? "text-ok" : "text-bad"}>{h.usable ? "✓" : "✗"}</span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-3 border-t border-border pt-4 text-sm sm:grid-cols-2 lg:grid-cols-3">
          <div>
            <div className="text-[11px] uppercase tracking-wide text-muted">Class</div>
            <span className={`mt-1 inline-flex rounded px-2 py-1 text-sm font-semibold ${CLASS_STYLE[quality.quality_class]}`}>
              {quality.quality_class}
            </span>
          </div>
          <div>
            <div className="text-[11px] uppercase tracking-wide text-muted">ENF detected</div>
            <div className={quality.enf_detected ? "text-ok" : "text-bad"}>{quality.enf_detected ? "Yes" : "No"}</div>
          </div>
          <div>
            <div className="text-[11px] uppercase tracking-wide text-muted">Clipping ratio</div>
            <div className="font-mono tabular-nums">{fmtNullable(quality.clipping_ratio, 5)}</div>
          </div>
          <div>
            <div className="text-[11px] uppercase tracking-wide text-muted">Noise floor</div>
            <div className="font-mono tabular-nums">{fmtNullable(quality.noise_floor_db, 1)} dB</div>
          </div>
          <div>
            <div className="text-[11px] uppercase tracking-wide text-muted">Harmonic consistency</div>
            <div className="font-mono tabular-nums">
              {quality.harmonic_consistency_hz === null ? "—" : `${(quality.harmonic_consistency_hz * 1000).toFixed(2)} mHz`}
            </div>
          </div>
          <div>
            <div className="text-[11px] uppercase tracking-wide text-muted">Valid windows</div>
            <div className="font-mono tabular-nums">{pct(quality.valid_window_fraction)}</div>
          </div>
        </div>

        {quality.reasons.length > 0 && (
          <div className="mt-4">
            <div className="text-[11px] uppercase tracking-wide text-muted">Reasons</div>
            <ul className="mt-1 list-disc space-y-1 pl-5 text-sm text-muted">
              {quality.reasons.map((r, i) => <li key={i}>{r}</li>)}
            </ul>
          </div>
        )}

        <div className="mt-4 grid grid-cols-1 gap-4 border-t border-border pt-4 sm:grid-cols-2">
          <div>
            <div className="text-[11px] uppercase tracking-wide text-muted">Work sample rates</div>
            <ul className="mt-1 space-y-0.5 font-mono text-xs tabular-nums">
              {Object.entries(extraction.work_fs_hz).map(([k, fs]) => (
                <li key={k} className="flex justify-between gap-3">
                  <span className="text-muted">k={k}</span>
                  <span>{fmtHz(fs, 1)}</span>
                </li>
              ))}
            </ul>
          </div>
          <div>
            <div className="text-[11px] uppercase tracking-wide text-muted">
              Fusion · {extraction.fusion_method ?? "—"}
            </div>
            <div className="mt-1 space-y-1">
              {weights.length === 0 && <div className="text-xs text-muted">—</div>}
              {weights.map(([k, w]) => (
                <div key={k} className="flex items-center gap-2 text-xs">
                  <span className="w-8 font-mono text-muted">k={k}</span>
                  <div className="h-1.5 flex-1 overflow-hidden rounded bg-panel-2">
                    <div className="h-full rounded" style={{ width: `${Math.max(0, Math.min(1, w)) * 100}%`, background: VIZ.cyan }} />
                  </div>
                  <span className="w-12 text-right font-mono tabular-nums">{w.toFixed(2)}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </Card>

      {ml && Object.keys(ml).length > 0 && (
        <Card
          title="ML assistant (advisory; deterministic features above are authoritative)"
          className="opacity-80"
          right={<DataKindBadge kind={extraction.audio.data_kind} />}
        >
          <dl className="grid grid-cols-1 gap-2 text-xs sm:grid-cols-2">
            {Object.entries(ml).map(([k, v]) => (
              <div key={k} className="flex justify-between gap-3 rounded bg-panel-2/60 px-2 py-1">
                <dt className="text-muted">{k}</dt>
                <dd className="font-mono text-text">{typeof v === "object" ? JSON.stringify(v) : String(v)}</dd>
              </div>
            ))}
          </dl>
        </Card>
      )}
    </div>
  );
}
