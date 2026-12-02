import clsx from "clsx";
import type { ReactNode } from "react";
import { Card } from "@/components/Card";

type Accent = "ok" | "warn" | "bad" | "info";

const TEXT: Record<Accent, string> = {
  ok: "text-ok", warn: "text-warn", bad: "text-bad", info: "text-info",
};

export function Stat({ label, value, sub, accent }: {
  label: string;
  value: ReactNode;
  sub?: ReactNode;
  accent?: Accent;
}): JSX.Element {
  return (
    <Card accent={accent}>
      <span className="text-xs font-medium uppercase tracking-wide text-muted">{label}</span>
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
