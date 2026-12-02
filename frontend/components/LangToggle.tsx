"use client";
import clsx from "clsx";
import { useT } from "@/lib/i18n";

// The one language control, used in the top bar and in the phone drawer.
export function LangToggle({ className }: { className?: string }): JSX.Element {
  const { lang, setLang } = useT();
  return (
    <div
      role="group"
      aria-label="Language"
      className={clsx("flex overflow-hidden rounded border border-input text-xs", className)}
    >
      {(["en", "ne"] as const).map((l) => (
        <button
          key={l}
          type="button"
          onClick={() => setLang(l)}
          aria-pressed={lang === l}
          className={clsx(
            "min-h-[40px] px-3 font-semibold transition-colors focus-ring",
            lang === l ? "bg-accent text-bg" : "text-muted hover:text-text",
          )}
        >
          {l === "en" ? "EN" : "नेपाली"}
        </button>
      ))}
    </div>
  );
}
