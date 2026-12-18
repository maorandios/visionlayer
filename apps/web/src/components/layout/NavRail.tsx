"use client";

import { ChevronsLeft, ChevronsRight } from "lucide-react";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";
import { ExperienceUserMenu } from "@/components/experience/ExperienceHeader";
import { t } from "@/i18n/he";
import { DESKTOP_RAIL_NAV, isNavActive } from "@/lib/navigation";
import { loadRailExpanded, saveRailExpanded } from "@/lib/workspace-prefs";

/**
 * Persistent desktop right-side navigation rail (RTL primary nav).
 * Compact by default; expandable for labels.
 */
export function NavRail() {
  const pathname = usePathname();
  const search = useSearchParams();
  const homeRail = pathname === "/" && !search.get("camera");
  const [expanded, setExpanded] = useState(false);

  useEffect(() => {
    setExpanded(loadRailExpanded(false));
  }, []);

  const toggle = () => {
    setExpanded((prev) => {
      const next = !prev;
      saveRailExpanded(next);
      return next;
    });
  };

  return (
    <aside
      className={`hidden h-full shrink-0 flex-col md:flex ${
        homeRail
          ? "w-24 bg-[#0E1011]"
          : `border-s border-border bg-header ${expanded ? "w-[11.5rem]" : "w-[4.25rem]"}`
      }`}
      data-testid="nav-rail"
      data-expanded={expanded ? "true" : "false"}
      aria-label={t("navPrimary")}
    >
      <nav className={`flex min-h-0 flex-1 flex-col ${homeRail ? "justify-between px-1.5 py-3" : "gap-0.5 overflow-y-auto p-1.5"}`}>
        {homeRail ? (
          DESKTOP_RAIL_NAV.map((item) => {
            const Icon = item.icon;
            const active = isNavActive(item, pathname);
            return (
              <Link
                key={item.href}
                href={item.href}
                title={item.label}
                aria-current={active ? "page" : undefined}
                data-testid={`nav-rail-${item.href === "/" ? "control" : item.href.slice(1)}`}
                className={`flex flex-col items-center justify-center gap-1.5 rounded-[10px] px-1 py-1 text-[11px] leading-none transition ${
                  active ? "font-medium text-accent" : "text-ink-muted hover:text-ink"
                }`}
              >
                <Icon className="h-6 w-6 shrink-0" strokeWidth={1.75} aria-hidden />
                <span className="max-w-full truncate">{item.shortLabel ?? item.label}</span>
              </Link>
            );
          })
        ) : (
          DESKTOP_RAIL_NAV.map((item) => {
            const Icon = item.icon;
            const active = isNavActive(item, pathname);
            return (
              <Link
                key={item.href}
                href={item.href}
                title={item.label}
                aria-current={active ? "page" : undefined}
                data-testid={`nav-rail-${item.href === "/" ? "control" : item.href.slice(1)}`}
                className={`flex min-h-11 items-center gap-2.5 rounded-sm px-2.5 text-[13px] transition ${
                  active ? "bg-selected font-medium text-accent" : "text-ink-muted hover:bg-toolbar hover:text-ink"
                } ${expanded ? "justify-start" : "justify-center"}`}
              >
                <Icon className="h-5 w-5 shrink-0" strokeWidth={1.75} aria-hidden />
                {expanded ? <span className="truncate">{item.label}</span> : <span className="sr-only">{item.label}</span>}
              </Link>
            );
          })
        )}
        {homeRail ? <ExperienceUserMenu /> : null}
      </nav>
      {homeRail ? null : (
      <button
        type="button"
        onClick={toggle}
        className="m-1.5 flex min-h-9 items-center justify-center gap-1 rounded-sm text-ink-faint hover:bg-white/5 hover:text-ink"
        data-testid="nav-rail-toggle"
        aria-label={expanded ? t("navCollapse") : t("navExpand")}
      >
        {expanded ? (
          <>
            <ChevronsRight className="h-4 w-4" aria-hidden />
            <span className="text-[10px]">{t("navCollapse")}</span>
          </>
        ) : (
          <ChevronsLeft className="h-4 w-4" aria-hidden />
        )}
      </button>
      )}
    </aside>
  );
}
