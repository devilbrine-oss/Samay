"use client";
import { useT } from "@/lib/i18n";
import { USE_MOCKS } from "@/lib/api";
import type { DataKind } from "@/lib/schemas";

export function PlaceholderBanner({ kind }: { kind?: DataKind }): JSX.Element | null {
  const { t } = useT();
  const show = USE_MOCKS || kind === "placeholder" || kind === "synthetic";
  if (!show) return null;
  return (
    <div
      role="note"
      data-testid="placeholder-banner"
      className="mb-4 w-full rounded border border-warn bg-warn-soft px-4 py-2 text-sm font-semibold text-warn"
    >
      {t("placeholder.banner")}
    </div>
  );
}
