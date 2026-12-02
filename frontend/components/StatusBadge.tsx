import clsx from "clsx";
import type { Status } from "@/lib/schemas";
import { dictionaries, useT, type Lang, type TKey } from "@/lib/i18n";

// Colour is never the only cue: every verdict also carries a glyph, and
// INCONCLUSIVE carries a dashed edge so "I don't know" reads as an expected
// result rather than a failure.
const STYLE: Record<Status, string> = {
  CONSISTENT_WITH_CLAIMED_INTERVAL: "border border-ok bg-ok-soft text-ok",
  INCONSISTENT_WITH_CLAIMED_INTERVAL: "border border-bad bg-bad-soft text-bad",
  EDIT_INDICATORS: "border border-warn bg-warn-soft text-warn",
  INCONCLUSIVE: "border border-dashed border-info bg-info-soft text-info",
  TECHNICAL_FAILURE: "border-[3px] border-double border-bad bg-transparent text-bad",
};

function Glyph({ status }: { status: Status }): JSX.Element {
  const common = {
    width: 14,
    height: 14,
    viewBox: "0 0 16 16",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.8,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true,
    className: "shrink-0",
  };
  if (status === "CONSISTENT_WITH_CLAIMED_INTERVAL") {
    return <svg {...common} data-glyph="check"><path d="M3 8.5 6.3 12 13 4.5" /></svg>;
  }
  if (status === "INCONSISTENT_WITH_CLAIMED_INTERVAL") {
    return (
      <svg {...common} data-glyph="not-equal">
        <path d="M3 6h10M3 10h10M12.5 2.5 3.5 13.5" />
      </svg>
    );
  }
  if (status === "EDIT_INDICATORS") {
    return (
      <svg {...common} data-glyph="break">
        <path d="M2 8h4M10 8h4M6.5 5.5 8 8l-1.5 2.5" />
      </svg>
    );
  }
  if (status === "INCONCLUSIVE") {
    return (
      <svg {...common} data-glyph="question">
        <path d="M6 6a2 2 0 1 1 2.6 1.9c-.6.2-.6.7-.6 1.1" />
        <circle cx="8" cy="12.2" r="0.2" fill="currentColor" />
      </svg>
    );
  }
  return (
    <svg {...common} data-glyph="warning">
      <path d="M8 2.5 14.5 13h-13L8 2.5ZM8 6.5v3.2M8 11.4v.1" />
    </svg>
  );
}

export function StatusBadge({ status, lang, size = "sm" }: {
  status: Status;
  lang?: Lang;
  size?: "sm" | "lg";
}): JSX.Element {
  const hook = useT();
  const l = lang ?? hook.lang;
  const label = dictionaries[l][`status.${status}` as TKey];
  return (
    <span
      data-testid="status-badge"
      className={clsx(
        "inline-flex items-center gap-2 rounded-full font-semibold",
        size === "lg" ? "px-4 py-2 text-base" : "px-3 py-1 text-sm",
        STYLE[status],
      )}
    >
      <Glyph status={status} />
      {label}
    </span>
  );
}
