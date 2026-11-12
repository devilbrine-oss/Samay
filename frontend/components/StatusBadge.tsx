import clsx from "clsx";
import type { Status } from "@/lib/schemas";
import { dictionaries, useT, type Lang, type TKey } from "@/lib/i18n";

const STYLE: Record<Status, string> = {
  CONSISTENT_WITH_CLAIMED_INTERVAL: "border border-ok/60 bg-ok/10 text-ok",
  INCONSISTENT_WITH_CLAIMED_INTERVAL: "border border-bad/60 bg-bad/10 text-bad",
  EDIT_INDICATORS: "border border-warn/60 bg-warn/10 text-warn",
  INCONCLUSIVE: "border border-info/50 bg-info/10 text-info",
  TECHNICAL_FAILURE: "border-2 border-bad bg-transparent text-bad",
};

const DOT: Record<Status, string> = {
  CONSISTENT_WITH_CLAIMED_INTERVAL: "bg-ok",
  INCONSISTENT_WITH_CLAIMED_INTERVAL: "bg-bad",
  EDIT_INDICATORS: "bg-warn",
  INCONCLUSIVE: "bg-info",
  TECHNICAL_FAILURE: "bg-bad",
};

export function StatusBadge({ status, lang }: { status: Status; lang?: Lang }): JSX.Element {
  const hook = useT();
  const l = lang ?? hook.lang;
  const label = dictionaries[l][`status.${status}` as TKey];
  return (
    <span
      data-testid="status-badge"
      className={clsx(
        "inline-flex items-center gap-2 rounded-md px-2.5 py-1 text-sm font-semibold",
        STYLE[status],
      )}
    >
      <span aria-hidden className={clsx("h-1.5 w-1.5 shrink-0 rounded-full", DOT[status])} />
      {label}
    </span>
  );
}
