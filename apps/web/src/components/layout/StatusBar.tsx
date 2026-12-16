"use client";

import { ChevronDown, Layers, LogOut, Menu, User } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { t } from "@/i18n/he";
import type { HealthLevel } from "@/lib/system-health";
import { useAuth } from "@/providers/AuthProvider";

type Props = {
  systemLevel: HealthLevel;
  /** Server-backed count of new (unclaimed) ops events. */
  newEvents: number;
  /** Server-backed in_progress count — shown separately from "new". */
  inProgressEvents?: number;
  /** Server-backed new+critical — optional distinct badge. */
  newCriticalEvents?: number;
  camerasOnline: number;
  camerasTotal: number;
  connectionStatus: "connected" | "connecting" | "disconnected";
  onOpenMenu?: () => void;
};

function formatNowHe(): string {
  try {
    return new Intl.DateTimeFormat("he-IL", {
      weekday: "short",
      day: "2-digit",
      month: "2-digit",
      year: "numeric",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    }).format(new Date());
  } catch {
    return new Date().toLocaleString("he-IL");
  }
}

/**
 * Global top header (~44px) — identity, clock, system/realtime status, user.
 * Event badges distinguish new vs in-progress; camera totals live in the ops strip.
 */
export function StatusBar({
  systemLevel,
  newEvents,
  inProgressEvents = 0,
  newCriticalEvents = 0,
  connectionStatus,
  onOpenMenu,
}: Props) {
  const { user, logout } = useAuth();
  const [now, setNow] = useState(formatNowHe);
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    const id = window.setInterval(() => setNow(formatNowHe()), 1000);
    return () => window.clearInterval(id);
  }, []);

  const statusLabel =
    systemLevel === "ok"
      ? t("homeSystemActive")
      : systemLevel === "attention"
        ? t("systemAttention")
        : t("homeSystemPartial");

  const connLabel =
    connectionStatus === "connected"
      ? t("connectionConnected")
      : connectionStatus === "connecting"
        ? t("connectionConnecting")
        : t("connectionDisconnected");

  const dotClass =
    systemLevel === "ok" ? "bg-success" : systemLevel === "attention" ? "bg-warning" : "bg-danger";

  const connDot =
    connectionStatus === "connected"
      ? "bg-success"
      : connectionStatus === "connecting"
        ? "bg-warning"
        : "bg-danger";

  const unresolved = newEvents + inProgressEvents;

  return (
    <header
      className="cc-header relative z-40 flex h-11 w-full shrink-0 items-center gap-3 border-b border-border px-3 text-[13px] sm:h-12"
      data-testid="ops-topbar"
      data-cc-statusbar
      dir="rtl"
    >
      {onOpenMenu ? (
        <button
          type="button"
          onClick={onOpenMenu}
          aria-label={t("navMenu")}
          data-testid="ops-menu-button"
          className="flex h-9 w-9 shrink-0 items-center justify-center rounded-sm text-ink-muted hover:bg-white/5 hover:text-ink md:hidden"
        >
          <Menu className="h-4 w-4" strokeWidth={1.75} aria-hidden />
        </button>
      ) : null}

      <Link href="/" className="flex shrink-0 items-center gap-2" aria-label={t("appName")}>
        <span className="flex h-7 w-7 items-center justify-center rounded-sm bg-accent/20 text-accent">
          <Layers className="h-3.5 w-3.5" aria-hidden />
        </span>
        <span className="text-[15px] font-semibold tracking-tight text-ink">{t("appName")}</span>
      </Link>

      <span
        className="hidden text-[13px] text-ink-muted tabular-nums sm:inline"
        data-testid="status-datetime"
        dir="ltr"
      >
        {now}
      </span>

      <div className="ms-auto flex min-w-0 items-center gap-2 sm:gap-3">
        <span
          className="hidden items-center gap-1.5 text-[13px] text-ink-muted md:inline-flex"
          data-testid="ops-system-status"
        >
          <span className={`inline-block h-2 w-2 rounded-full ${dotClass}`} aria-hidden />
          {statusLabel}
        </span>

        <span
          className="hidden items-center gap-1.5 text-[13px] text-ink-muted lg:inline-flex"
          data-testid="status-connection"
        >
          <span className={`inline-block h-2 w-2 rounded-full ${connDot}`} aria-hidden />
          {connLabel}
        </span>

        {newCriticalEvents > 0 ? (
          <Link
            href="/events?state=new&severity=critical"
            className="rounded-sm border border-danger/45 bg-danger-soft px-2 py-1 text-[12px] font-semibold text-danger"
            data-testid="ops-new-critical"
            title={t("statusStripNewCritical")}
          >
            {newCriticalEvents} {t("headerNewCritical")}
          </Link>
        ) : null}

        {unresolved > 0 ? (
          <Link
            href="/events?state=new"
            className="rounded-sm border border-border bg-surface px-2 py-1 text-[12px] font-medium text-ink"
            data-testid="ops-new-events"
            title={`${t("headerNewEvents")}: ${newEvents} · ${t("headerInProgress")}: ${inProgressEvents}`}
          >
            {unresolved} {t("headerUnresolved")}
          </Link>
        ) : null}

        <div className="relative">
          <button
            type="button"
            className="flex items-center gap-1.5 rounded-sm px-1.5 py-1.5 text-[13px] text-ink-muted hover:bg-white/5 hover:text-ink"
            data-testid="status-user-menu"
            aria-expanded={menuOpen}
            onClick={() => setMenuOpen((v) => !v)}
          >
            <User className="h-4 w-4" aria-hidden />
            <span className="max-w-[8rem] truncate font-medium">{user?.username ?? "—"}</span>
            <ChevronDown className="h-3.5 w-3.5 opacity-60" aria-hidden />
          </button>
          {menuOpen ? (
            <>
              <button
                type="button"
                className="fixed inset-0 z-40 cursor-default"
                aria-label={t("close")}
                onClick={() => setMenuOpen(false)}
              />
              <div
                className="absolute end-0 top-full z-50 mt-1 min-w-[10rem] border border-border bg-surface py-1 text-[13px]"
                role="menu"
              >
                <Link
                  href="/admin"
                  className="block px-3 py-2 text-ink-muted hover:bg-toolbar hover:text-ink"
                  onClick={() => setMenuOpen(false)}
                >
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
  );
}
