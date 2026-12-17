"use client";

import { ChevronDown, Layers, LogOut, Menu, Search, User } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { CommandPalette } from "@/components/experience/CommandPalette";
import { t } from "@/i18n/he";
import { levelLabelHe, type HealthLevel } from "@/lib/system-health";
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

/** Compact home header. Existing wordmark, measured status, command search. */
export function ExperienceHeader({
  aiRuntime,
  availableCameras,
  enabledCameras,
  connectionStatus,
  systemLevel = "ok",
  onOpenMenu,
}: Props) {
  const { user, logout } = useAuth();
  const [now, setNow] = useState(formatClock);
  const [menuOpen, setMenuOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);

  useEffect(() => {
    const id = window.setInterval(() => setNow(formatClock()), 1000);
    return () => window.clearInterval(id);
  }, []);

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

  const countLabel = availableCameras == null ? `—/${enabledCameras}` : `${availableCameras}/${enabledCameras}`;

  return (
    <>
      <header
        className="relative z-40 grid h-14 w-full shrink-0 grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-6 bg-[#101213] px-5"
        data-testid="experience-header"
        dir="rtl"
      >
        <div className="flex min-w-0 items-center gap-3">
          {onOpenMenu ? (
            <button
              type="button"
              onClick={onOpenMenu}
              aria-label={t("navMenu")}
              data-testid="ops-menu-button"
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-md text-ink-muted hover:bg-white/5 hover:text-ink md:hidden"
            >
              <Menu className="h-4 w-4" strokeWidth={1.75} aria-hidden />
            </button>
          ) : null}
          <Link href="/" className="flex shrink-0 items-center gap-2" aria-label={t("appName")}>
            <span className="flex h-7 w-7 items-center justify-center rounded-md bg-accent/15 text-accent">
              <Layers className="h-3.5 w-3.5" aria-hidden />
            </span>
            <span className="text-[15px] font-semibold tracking-tight text-ink">{t("appName")}</span>
          </Link>
        </div>

        <button
          type="button"
          data-testid="experience-search"
          onClick={() => setSearchOpen(true)}
          className="vl-motion flex h-9 w-[clamp(440px,30vw,560px)] max-w-full items-center gap-2 rounded-[10px] border border-transparent bg-[#1C2021] px-3 text-[13px] text-ink-muted transition hover:bg-[#222729]"
          dir="rtl"
        >
          <Search className="h-3.5 w-3.5 shrink-0" aria-hidden />
          <span className="min-w-0 flex-1 truncate text-start">{t("x2Search")}</span>
          <kbd className="hidden text-[11px] text-ink-faint sm:inline" dir="ltr">
            Ctrl+K
          </kbd>
        </button>

        <div className="flex min-w-0 items-center justify-end gap-3">
          <span className="hidden items-center gap-1.5 whitespace-nowrap text-[13px] text-ink-muted sm:inline-flex" data-testid="experience-camera-count">
            <span className="tabular-nums text-ink" dir="ltr">
              {countLabel}
            </span>
            <span className="hidden 2xl:inline">{t("x2Cameras")}</span>
          </span>

          {aiRuntime === "active" ? (
            <span className="hidden items-center gap-1.5 whitespace-nowrap text-[13px] text-accent lg:inline-flex" data-testid="status-ai-runtime" data-ai="active">
              <span className="inline-block h-2 w-2 rounded-full bg-accent" aria-hidden />
              {t("liAiActive")}
            </span>
          ) : aiRuntime === "inactive" ? (
            <span className="hidden items-center gap-1.5 whitespace-nowrap text-[13px] text-warning lg:inline-flex" data-testid="status-ai-runtime" data-ai="inactive">
              <span className="inline-block h-2 w-2 rounded-full bg-warning" aria-hidden />
              {t("liAiInactive")}
            </span>
          ) : null}

          <span
            className={`hidden items-center gap-1.5 whitespace-nowrap text-[13px] lg:inline-flex ${systemLevel === "ok" ? "text-ink-muted" : "text-warning"}`}
            data-testid="ops-system-status"
          >
            <span
              className={`inline-block h-2 w-2 rounded-full ${
                systemLevel === "ok" ? "bg-success" : systemLevel === "attention" ? "bg-warning" : "bg-danger"
              }`}
              aria-hidden
            />
            {levelLabelHe(systemLevel)}
          </span>

          {connectionStatus !== "connected" ? (
            <span className="hidden items-center gap-1.5 text-[13px] text-warning lg:inline-flex" data-testid="status-connection">
              <span className={`inline-block h-2 w-2 rounded-full ${connectionStatus === "connecting" ? "bg-warning" : "bg-danger"}`} aria-hidden />
              {connectionStatus === "connecting" ? t("connectionConnecting") : t("connectionDisconnected")}
            </span>
          ) : null}

          <span className="hidden text-[13px] tabular-nums text-ink-muted md:inline" data-testid="status-datetime" dir="ltr">
            {now}
          </span>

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
      </header>
      {searchOpen ? <CommandPalette onClose={() => setSearchOpen(false)} /> : null}
    </>
  );
}
