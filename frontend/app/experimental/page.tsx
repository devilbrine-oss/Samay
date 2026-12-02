"use client";
// Experimental area: advisory signals that sit beside the ENF investigation and
// are never merged into its verdict. Kept on its own page so nothing here can be
// mistaken for the ENF answer on the Overview.
import { useT } from "@/lib/i18n";
import { HybridDetectionPanel } from "@/components/HybridDetectionPanel";

export default function ExperimentalPage(): JSX.Element {
  const { t } = useT();

  return (
    <div className="space-y-4">
      <header className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-xl font-semibold text-text">{t("experimental.title")}</h1>
          <span className="rounded-full border border-info bg-info-soft px-2 py-0.5 text-xs font-semibold uppercase tracking-wide text-info">
            {t("experimental.tag")}
          </span>
        </div>
        <p
          role="note"
          className="max-w-3xl rounded border-l-[3px] border-warn bg-warn-soft px-3 py-2 text-[13px] leading-relaxed text-text"
          style={{ borderLeftColor: "var(--warn)" }}
        >
          {t("experimental.note")}
        </p>
      </header>

      <HybridDetectionPanel />
    </div>
  );
}
