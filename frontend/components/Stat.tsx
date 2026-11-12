import clsx from "clsx";
import type { ReactNode } from "react";
import { Card } from "@/components/Card";

type Accent = "ok" | "warn" | "bad" | "info";

const TEXT: Record<Accent, string> = {
  ok: "text-ok", warn: "text-warn", bad: "text-bad", info: "text-info",
};
const DOT: Record<Accent, string> = {
  ok: "bg-ok", warn: "bg-warn", bad: "bg-bad", info: "bg-info",
};

export function Stat({ label, value, sub, accent }: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  accent?: Accent;
}): JSX.Element {
  return (
    <Card accent={accent ?? "info"}>
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11px] uppercase tracking-[0.14em] text-muted">{label}</span>
        <span aria-hidden className={clsx("h-1.5 w-1.5 rounded-full", DOT[accent ?? "info"])} />
      </div>
      <div
        className={clsx(
          "mt-2 text-right font-mono text-[28px] leading-none tabular-nums xl:text-[32px]",
          accent ? TEXT[accent] : "text-text",
        )}
      >
        {value}
      </div>
      {sub && <div className="mt-2 flex justify-end text-xs text-muted">{sub}</div>}
    </Card>
  );
}
