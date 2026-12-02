"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import clsx from "clsx";
import { useT, type TKey } from "@/lib/i18n";

type Group = "start" | "investigate" | "records" | "reference";
type NavItem = { href: string; key: TKey; group: Group; num?: string; tag?: TKey; icon: JSX.Element };

const stroke = { fill: "none", stroke: "currentColor", strokeWidth: 1.6, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };
const svg = (children: JSX.Element): JSX.Element => (
  <svg viewBox="0 0 20 20" width="16" height="16" aria-hidden {...stroke}>{children}</svg>
);

// Grouped by what the examiner is doing, not by internal jargon. The
// investigation steps keep their pipeline order (1–4).
const NAV: NavItem[] = [
  { href: "/", key: "nav.overview", group: "start", icon: svg(<><rect x="3" y="3" width="6" height="6" rx="1" /><rect x="11" y="3" width="6" height="6" rx="1" /><rect x="3" y="11" width="6" height="6" rx="1" /><rect x="11" y="11" width="6" height="6" rx="1" /></>) },
  { href: "/examine", key: "nav.examine", group: "investigate", num: "1", icon: svg(<><path d="M4 12V8M7 14V6M10 16V4M13 13V7M16 11V9" /></>) },
  { href: "/extraction", key: "nav.extraction", group: "investigate", num: "2", icon: svg(<><path d="M3 14c3 0 3-8 6-8s3 8 6 8" /><circle cx="9" cy="6" r="1.4" /></>) },
  { href: "/matching", key: "nav.matching", group: "investigate", num: "3", icon: svg(<><path d="M3 13c2.5 0 2.5-6 5-6s2.5 6 5 6" /><path d="M6 16h9" /><path d="M13 13.5 15 16l-2 2.5" /></>) },
  { href: "/edits", key: "nav.edits", group: "investigate", num: "4", icon: svg(<><path d="M3 10h5l2-4 2 8 2-4h3" /><path d="M10 2v3M10 15v3" /></>) },
  { href: "/evidence", key: "nav.evidence", group: "records", icon: svg(<><rect x="3" y="3" width="14" height="14" rx="1.6" /><path d="M6.5 7h7M6.5 10h7M6.5 13h4" /></>) },
  { href: "/reports", key: "nav.reports", group: "records", icon: svg(<><rect x="4" y="2.5" width="12" height="15" rx="1.6" /><path d="M7 7h6M7 10.5h6M7 14h3.5" /></>) },
  { href: "/live", key: "nav.live", group: "reference", icon: svg(<path d="M2 11h3l2-6 3 11 2.5-8 1.8 3H18" />) },
  // Advisory only: tagged so it is never read as another investigation step.
  { href: "/experimental", key: "nav.experimental", group: "reference", tag: "experimental.tag", icon: svg(<><circle cx="10" cy="10" r="6.5" /><path d="M10 6.5v4l2.5 1.5" /></>) },
];

const GROUPS: Array<{ id: Group; label: TKey }> = [
  { id: "start", label: "nav.group.start" },
  { id: "investigate", label: "nav.group.investigate" },
  { id: "records", label: "nav.group.records" },
  { id: "reference", label: "nav.group.reference" },
];

export function Sidebar({ onNavigate, className }: {
  onNavigate?: () => void;
  className?: string;
}): JSX.Element {
  const pathname = usePathname();
  const { t } = useT();
  return (
    <nav aria-label="Primary" className={clsx("shrink-0", className)}>
      <div className="space-y-5 p-3">
        {GROUPS.map((group) => (
          <div key={group.id}>
            <div className="px-3 pb-1 text-xs font-semibold uppercase tracking-wide text-muted">
              {t(group.label)}
            </div>
            <ul className="space-y-0.5">
              {NAV.filter((n) => n.group === group.id).map((item) => {
                const active = pathname === item.href;
                return (
                  <li key={item.href}>
                    <Link
                      href={item.href}
                      onClick={onNavigate}
                      aria-current={active ? "page" : undefined}
                      className={clsx(
                        "relative flex min-h-[40px] items-center gap-2.5 rounded px-3 py-2 text-sm transition-colors focus-ring",
                        active
                          ? "bg-accent-soft font-semibold text-accent"
                          : "text-muted hover:bg-panel-2 hover:text-text",
                      )}
                    >
                      {active && (
                        <span aria-hidden className="absolute left-0 top-1/2 h-6 w-[3px] -translate-y-1/2 rounded-r bg-accent" />
                      )}
                      {item.num && (
                        <span aria-hidden className={clsx("w-3 font-mono text-xs tabular-nums", active ? "text-accent" : "text-muted")}>
                          {item.num}
                        </span>
                      )}
                      <span aria-hidden>{item.icon}</span>
                      <span className="flex-1">{t(item.key)}</span>
                      {item.tag && (
                        <span className="rounded-full bg-info-soft px-1.5 py-0.5 text-xs font-semibold uppercase tracking-wide text-info">
                          {t(item.tag)}
                        </span>
                      )}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}

        <div className="space-y-1 border-t border-border px-3 pt-3 text-xs leading-relaxed text-muted">
          <p>{t("shell.notice1")}</p>
          <p>{t("shell.notice2")}</p>
        </div>
      </div>
    </nav>
  );
}
