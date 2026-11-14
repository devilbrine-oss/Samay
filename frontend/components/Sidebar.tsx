"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import clsx from "clsx";
import { useT, type TKey } from "@/lib/i18n";

type NavItem = { href: string; key: TKey; group: string; icon: JSX.Element };

const stroke = { fill: "none", stroke: "currentColor", strokeWidth: 1.6, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };
const svg = (children: JSX.Element): JSX.Element => (
  <svg viewBox="0 0 20 20" width="16" height="16" aria-hidden {...stroke}>{children}</svg>
);

const NAV: NavItem[] = [
  { href: "/", key: "nav.overview", group: "MONITOR", icon: svg(<><rect x="3" y="3" width="6" height="6" rx="1" /><rect x="11" y="3" width="6" height="6" rx="1" /><rect x="3" y="11" width="6" height="6" rx="1" /><rect x="11" y="11" width="6" height="6" rx="1" /></>) },
  { href: "/live", key: "nav.live", group: "MONITOR", icon: svg(<path d="M2 11h3l2-6 3 11 2.5-8 1.8 3H18" />) },
  { href: "/examine", key: "nav.examine", group: "ANALYSE", icon: svg(<><path d="M4 12V8M7 14V6M10 16V4M13 13V7M16 11V9" /></>) },
  { href: "/extraction", key: "nav.extraction", group: "ANALYSE", icon: svg(<><path d="M3 14c3 0 3-8 6-8s3 8 6 8" /><circle cx="9" cy="6" r="1.4" /></>) },
  { href: "/matching", key: "nav.matching", group: "ANALYSE", icon: svg(<><path d="M3 13c2.5 0 2.5-6 5-6s2.5 6 5 6" /><path d="M6 16h9" /><path d="M13 13.5 15 16l-2 2.5" /></>) },
  { href: "/edits", key: "nav.edits", group: "ANALYSE", icon: svg(<><path d="M3 10h5l2-4 2 8 2-4h3" /><path d="M10 2v3M10 15v3" /></>) },
  { href: "/evidence", key: "nav.evidence", group: "MONITOR", icon: svg(<><rect x="3" y="3" width="14" height="14" rx="1.6" /><path d="M6.5 7h7M6.5 10h7M6.5 13h4" /></>) },
  { href: "/reports", key: "nav.reports", group: "OUTPUT", icon: svg(<><rect x="4" y="2.5" width="12" height="15" rx="1.6" /><path d="M7 7h6M7 10.5h6M7 14h3.5" /></>) },
];

const GROUPS = ["MONITOR", "ANALYSE", "OUTPUT"];

export function Sidebar({ open, onNavigate }: { open: boolean; onNavigate?: () => void }): JSX.Element {
  const pathname = usePathname();
  const { t } = useT();
  return (
    <nav
      aria-label="Primary"
      className={clsx(
        "shrink-0 border-r border-border bg-panel/80 backdrop-blur-sm",
        "lg:sticky lg:top-16 lg:block lg:h-[calc(100vh-4rem)] lg:w-60 lg:overflow-y-auto",
        open ? "block w-full" : "hidden w-0",
      )}
    >
      <div className="space-y-5 p-3">
        {GROUPS.map((group) => (
          <div key={group}>
            <div className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-[0.18em] text-muted/70">
              {group}
            </div>
            <ul className="space-y-0.5">
              {NAV.filter((n) => n.group === group).map((item) => {
                const active = pathname === item.href;
                return (
                  <li key={item.href}>
                    <Link
                      href={item.href}
                      onClick={onNavigate}
                      aria-current={active ? "page" : undefined}
                      className={clsx(
                        "group relative flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition-colors focus-ring",
                        active
                          ? "bg-panel-2 text-accent"
                          : "text-muted hover:bg-panel-2/70 hover:text-text",
                      )}
                    >
                      <span
                        aria-hidden
                        className={clsx(
                          "absolute left-0 top-1/2 h-5 w-0.5 -translate-y-1/2 rounded-r bg-accent transition-opacity",
                          active ? "opacity-100" : "opacity-0",
                        )}
                      />
                      <span className={active ? "text-accent" : "text-muted group-hover:text-text"}>{item.icon}</span>
                      {t(item.key)}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
        <p className="px-3 text-[10px] leading-relaxed text-muted/70">
          Experimental ENF analysis. Timestamp uncertainty is uncalibrated.
        </p>
      </div>
    </nav>
  );
}
