"use client";
import { describeError } from "@/lib/errors";
import { useT } from "@/lib/i18n";

/** One sentence a person can act on; the raw code stays available but folded. */
export function ErrorState({
  error, message, onRetry,
}: {
  error?: unknown;
  message?: string;
  onRetry?: () => void;
}): JSX.Element {
  const { t } = useT();
  const described = describeError(error ?? message ?? null);
  const text = described ? t(described.key) : t("errors.internal");

  return (
    <div role="alert" className="rounded-lg border border-bad bg-bad-soft px-4 py-3 text-sm">
      <div className="font-semibold text-bad">{t("errors.title")}</div>
      <p className="mt-1 leading-relaxed text-text">{text}</p>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="mt-3 min-h-[40px] rounded border border-bad px-4 text-sm font-semibold text-bad focus-ring"
        >
          {t("common.retry")}
        </button>
      )}
      {described && (
        <details className="mt-2">
          <summary className="min-h-[40px] cursor-pointer select-none py-2 text-xs text-muted focus-ring">
            {t("common.technicalDetails")}
          </summary>
          <code className="block break-all font-mono text-xs leading-relaxed text-muted">
            {described.technical}
          </code>
        </details>
      )}
    </div>
  );
}
