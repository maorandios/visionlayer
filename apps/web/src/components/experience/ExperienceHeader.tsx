"use client";

import { LogOut, Menu, User } from "lucide-react";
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

/** Account control: settings and logout. Anchored to the bottom of the right rail. */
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
      <div className="relative">
        {chrome?.onOpenMenu ? (
          <button
            type="button"
            onClick={chrome.onOpenMenu}
            aria-label={t("navMenu")}
            data-testid="ops-menu-button"
            className="mb-1 flex h-9 w-full items-center justify-center rounded-[10px] text-ink-muted hover:bg-white/5 hover:text-ink md:hidden"
          >
            <Menu className="h-4 w-4" strokeWidth={1.75} aria-hidden />
          </button>
        ) : null}
        <button
          type="button"
          className="flex w-full flex-col items-center justify-center gap-1.5 rounded-[10px] px-1 py-1 text-[11px] leading-none text-ink-muted hover:text-ink"
          data-testid="status-user-menu"
          aria-expanded={menuOpen}
          onClick={() => setMenuOpen((open) => !open)}
        >
          <User className="h-6 w-6 shrink-0" strokeWidth={1.75} aria-hidden />
          <span className="max-w-full truncate">{user?.username ?? "—"}</span>
        </button>
        {menuOpen ? (
          <>
            <button type="button" className="fixed inset-0 z-40 cursor-default" aria-label={t("close")} onClick={() => setMenuOpen(false)} />
            <div className="absolute bottom-full right-0 z-50 mb-1 min-w-[10rem] rounded-lg border border-[#303637] bg-[#141718] py-1 text-[13px]" role="menu" dir="rtl">
              <Link href="/admin" className="block px-3 py-2 text-ink-muted hover:bg-white/5 hover:text-ink" onClick={() => setMenuOpen(false)}>
                {t("navAdmin")}
              </Link>
              <button
                type="button"
                className="flex w-full items-center gap-2 px-3 py-2 text-start text-ink-muted hover:bg-white/5 hover:text-ink"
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
      {searchOpen ? <CommandPalette onClose={() => setSearchOpen(false)} /> : null}
    </>
  );
}
