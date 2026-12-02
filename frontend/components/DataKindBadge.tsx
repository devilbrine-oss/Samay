import clsx from "clsx";
import type { DataKind } from "@/lib/schemas";
import { useT } from "@/lib/i18n";

// Data provenance is always visible: a simulated or synthetic signal must be
// impossible to mistake for a measurement.
export function DataKindBadge({ kind }: { kind: DataKind }): JSX.Element {
  const { t } = useT();
  const base = "inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-semibold";
  if (kind === "live") {
    return (
      <span className={clsx(base, "border border-accent bg-accent text-bg")} data-testid="data-kind-badge">
        <span className="h-2 w-2 rounded-full bg-bg animate-pulseDot" aria-hidden />
        {t("dataKind.live")}
      </span>
    );
  }
  if (kind === "synthetic") {
    return (
      <span
        className={clsx(base, "border border-warn bg-warn-soft text-warn warn-striped")}
        data-testid="data-kind-badge"
      >
        {t("dataKind.synthetic")}
      </span>
    );
  }
  if (kind === "measured") {
    return (
      <span className={clsx(base, "border border-ok text-ok")} data-testid="data-kind-badge">
        {t("dataKind.measured")}
      </span>
    );
  }
  return (
    <span
      className={clsx(base, "border border-muted text-muted placeholder-striped")}
      data-testid="data-kind-badge"
    >
      {t("dataKind.placeholder")}
    </span>
  );
}
