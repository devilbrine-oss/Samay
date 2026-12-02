"use client";
import clsx from "clsx";
import { useT } from "@/lib/i18n";
import { formatKathmandu, formatUtc } from "@/lib/format";
import { utcToZoneInput, zoneInputToUtc, type ClaimZone } from "@/lib/timeZone";

// The examiner picks the zone they think in; the value kept by the page is
// always UTC. Scenarios arrive as UTC and are shown converted.
export function ClaimStep({
  zone, onZoneChange, startUtc, endUtc, onStartChange, onEndChange,
  noClaim, onNoClaimChange, durationS, disabled,
}: {
  zone: ClaimZone;
  onZoneChange: (zone: ClaimZone) => void;
  startUtc: string | null;
  endUtc: string | null;
  onStartChange: (iso: string | null) => void;
  onEndChange: (iso: string | null) => void;
  noClaim: boolean;
  onNoClaimChange: (value: boolean) => void;
  durationS: number | null;
  disabled?: boolean;
}): JSX.Element {
  const { t } = useT();
  const locked = Boolean(disabled) || noClaim;
  const startValue = utcToZoneInput(startUtc, zone);
  const endValue = utcToZoneInput(endUtc, zone);
  const other = zone === "npt" ? formatUtc : formatKathmandu;

  return (
    <div className="space-y-3">
      <h3 className="text-base font-semibold text-text">{t("examine.claim.title")}</h3>

      <div role="group" aria-label={t("examine.claimedInterval")} className="inline-flex overflow-hidden rounded border border-input text-sm">
        {(["npt", "utc"] as const).map((z) => (
          <button
            key={z}
            type="button"
            onClick={() => onZoneChange(z)}
            aria-pressed={zone === z}
            disabled={locked}
            className={clsx(
              "min-h-[40px] px-3 font-medium transition-colors focus-ring disabled:opacity-40",
              zone === z ? "bg-accent text-bg" : "text-muted hover:text-text",
            )}
          >
            {t(z === "npt" ? "examine.zone.npt" : "examine.zone.utc")}
          </button>
        ))}
      </div>

      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <label className="text-sm text-text">
          {t("common.start")}
          <input
            type="datetime-local"
            value={startValue}
            disabled={locked}
            onChange={(e) => {
              // Keep the UTC instant; the input value belongs to the selected zone.
              onStartChange(zoneInputToUtc(e.target.value, zone));
            }}
            className="mt-1 h-10 w-full rounded border border-input bg-panel px-2 font-mono text-sm text-text focus-ring disabled:opacity-40"
          />
        </label>
        <label className="text-sm text-text">
          {t("common.end")}
          <input
            type="datetime-local"
            value={endValue}
            disabled={locked}
            onChange={(e) => {
              onEndChange(zoneInputToUtc(e.target.value, zone));
            }}
            className="mt-1 h-10 w-full rounded border border-input bg-panel px-2 font-mono text-sm text-text focus-ring disabled:opacity-40"
          />
        </label>
      </div>

      {!noClaim && startUtc && endUtc && (
        <p className="text-xs text-muted">
          {t("examine.claim.otherZone")}{" "}
          <span className="font-mono">{other(startUtc)} → {other(endUtc)}</span>
        </p>
      )}

      {!noClaim && durationS !== null && durationS > 0 && startUtc && (
        <button
          type="button"
          disabled={locked}
          onClick={() => onEndChange(new Date(new Date(startUtc).getTime() + durationS * 1000).toISOString())}
          className="min-h-[40px] rounded border border-input px-3 text-sm text-text hover:bg-panel-2 focus-ring disabled:opacity-40"
        >
          {t("examine.claim.setEnd")}
        </button>
      )}

      <div className="border-t border-border pt-3">
        <label className="flex items-start gap-2.5 text-sm text-text">
          <input
            type="checkbox"
            checked={noClaim}
            disabled={disabled}
            onChange={(e) => onNoClaimChange(e.target.checked)}
            className="mt-0.5 h-4 w-4 accent-accent focus-ring"
          />
          <span>{t("examine.claim.noClaim")}</span>
        </label>
        <p className="mt-1 pl-6 text-xs leading-relaxed text-muted">{t("examine.claim.noClaimNote")}</p>
      </div>
    </div>
  );
}
