import type { ReactNode } from "react";

const TONE = {
  ok: "border-ok bg-ok-soft text-ok",
  warn: "border-warn bg-warn-soft text-warn",
  bad: "border-bad bg-bad-soft text-bad",
  muted: "border-border bg-panel-2 text-muted",
} as const;

/** A compact fact chip; colour is a hint, the words carry the meaning. */
export function Chip({ tone = "muted", children }: {
  tone?: keyof typeof TONE;
  children: ReactNode;
}): JSX.Element {
  return (
    <span className={`inline-flex min-h-[28px] items-center rounded-full border px-2.5 text-xs ${TONE[tone]}`}>
      {children}
    </span>
  );
}
