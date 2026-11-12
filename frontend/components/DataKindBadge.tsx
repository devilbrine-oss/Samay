import clsx from "clsx";
import type { DataKind } from "@/lib/schemas";
import { useT } from "@/lib/i18n";

export function DataKindBadge({ kind }: { kind: DataKind }): JSX.Element {
  const { t } = useT();
  const base = "inline-flex items-center gap-1.5 rounded px-2 py-0.5 text-xs font-semibold uppercase tracking-wide";
  if (kind === "live") {
    return (
      <span className={clsx(base, "border border-accent text-accent")} data-testid="data-kind-badge">
        <span className="h-2 w-2 rounded-full bg-accent animate-pulseDot" aria-hidden />
        {t("dataKind.live")}
      </span>
    );
  }
  if (kind === "synthetic") {
    return <span className={clsx(base, "border border-warn text-warn")} data-testid="data-kind-badge">{t("dataKind.synthetic")}</span>;
  }
  if (kind === "measured") {
    return <span className={clsx(base, "border border-ok text-ok")} data-testid="data-kind-badge">{t("dataKind.measured")}</span>;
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
