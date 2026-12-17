"use client";

import { ChevronDown, LogOut, Menu, User } from "lucide-react";
import Link from "next/link";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { CommandPalette } from "@/components/experience/CommandPalette";
import { t } from "@/i18n/he";
import type { HealthLevel } from "@/lib/system-health";
import type { AiRuntime } from "@/lib/use-ai-runtime";
import { useAuth } from "@/providers/AuthProvider";

type Props = {
  aiRuntime: AiRuntime;
  availableCameras: number | null;
  enabledCameras: number;
  connectionStatus: "connected" | "connecting" | "disconnected";
  systemLevel?: HealthLevel;
  onOpenMenu?: () => void;
};

function formatClock(): string {
  try {
    return new Intl.DateTimeFormat("he-IL", {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    }).format(new Date());
  } catch {
    return "";
  }
}

const ExperienceChromeContext = createContext<Props | null>(null);

/** Supplies the home bar from the shell so it can sit in the left column only. */
export function ExperienceChromeProvider({ children, ...chrome }: Props & { children: ReactNode }) {
  return <ExperienceChromeContext.Provider value={chrome}>{children}</ExperienceChromeContext.Provider>;
}

export function useExperienceChrome(): Props | null {
  return useContext(ExperienceChromeContext);
}

/** Running clock. 13px bumped by 10%. */
export function ExperienceClock() {
  const [now, setNow] = useState(formatClock);
  useEffect(() => {
    const id = window.setInterval(() => setNow(formatClock()), 1000);
    return () => window.clearInterval(id);
  }, []);
  return (
    <span className="text-[14.3px] tabular-nums text-white" data-testid="status-datetime" dir="ltr">
      {now}
    </span>
  );
}

/** User menu, kept as it was. Sits at the far left of the camera strip. */
export function ExperienceUserMenu() {
  const chrome = useContext(ExperienceChromeContext);
  const { user, logout } = useAuth();
  const [menuOpen, setMenuOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setSearchOpen((open) => !open);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <>
      <div className="flex shrink-0 items-center gap-1">
        {chrome?.onOpenMenu ? (
          <button
            type="button"
            onClick={chrome.onOpenMenu}
            aria-label={t("navMenu")}
            data-testid="ops-menu-button"
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md text-ink-muted hover:bg-white/5 hover:text-ink md:hidden"
          >
            <Menu className="h-4 w-4" strokeWidth={1.75} aria-hidden />
          </button>
        ) : null}
        <div className="relative">
          <button
            type="button"
            className="flex items-center gap-1.5 rounded-md px-1.5 py-1.5 text-[13px] text-ink-muted hover:bg-white/5 hover:text-ink"
            data-testid="status-user-menu"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((open) => !open)}
          >
            <User className="h-4 w-4" aria-hidden />
            <span className="hidden max-w-[8rem] truncate font-medium sm:inline">{user?.username ?? "—"}</span>
            <ChevronDown className="h-3.5 w-3.5 opacity-60" aria-hidden />
          </button>
          {menuOpen ? (
            <>
              <button type="button" className="fixed inset-0 z-40 cursor-default" aria-label={t("close")} onClick={() => setMenuOpen(false)} />
              <div className="absolute end-0 top-full z-50 mt-1 min-w-[10rem] rounded-lg border border-border bg-surface py-1 text-[13px]" role="menu" dir="rtl">
                <Link href="/admin" className="block px-3 py-2 text-ink-muted hover:bg-toolbar hover:text-ink" onClick={() => setMenuOpen(false)}>
                  {t("navAdmin")}
                </Link>
                <button
                  type="button"
                  className="flex w-full items-center gap-2 px-3 py-2 text-start text-ink-muted hover:bg-toolbar hover:text-ink"
                  onClick={() => {
                    setMenuOpen(false);
                    void logout();
                  }}
                >
                  <LogOut className="h-3.5 w-3.5" aria-hidden />
                  {t("logout")}
                </button>
              </div>
            </>
          ) : null}
        </div>
      </div>
      {searchOpen ? <CommandPalette onClose={() => setSearchOpen(false)} /> : null}
    </>
  );
}
