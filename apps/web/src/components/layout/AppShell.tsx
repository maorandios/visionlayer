"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useMemo, useState } from "react";
import { BottomNav } from "@/components/layout/BottomNav";
import { DrawerMenu } from "@/components/layout/DrawerMenu";
import { NavRail } from "@/components/layout/NavRail";
import { StatusBar } from "@/components/layout/StatusBar";
import { ToastHost } from "@/components/ui/ToastHost";
import { resolveCameraUiStatus } from "@/lib/camera-status";
import { api } from "@/lib/api";
import { fetchSystemHealth, type HealthLevel } from "@/lib/system-health";
import { isSetupComplete } from "@/lib/setup-storage";
import { useAuth } from "@/providers/AuthProvider";
import { useCatalog } from "@/providers/CatalogProvider";
import { useEvents } from "@/providers/EventsProvider";
import { isVirtualCamera } from "@/providers/CatalogProvider";

/** Routes that take over the screen (no chrome): the Rule Wizard. */
export function isFocusRoute(pathname: string | null): boolean {
  if (!pathname) return false;
  return /^\/rules\/[^/]+$/.test(pathname) || pathname === "/rules/new";
}

/** Full-bleed operational workspaces — no max-width centering. */
function isFullBleedRoute(pathname: string | null): boolean {
  if (!pathname) return true;
  return (
    pathname === "/" ||
    pathname === "/events" ||
    pathname.startsWith("/events/") ||
    pathname === "/cameras" ||
    pathname.startsWith("/cameras/") ||
    pathname === "/investigation" ||
    pathname === "/activity" ||
    pathname === "/insights" ||
    pathname === "/admin" ||
    pathname.startsWith("/dev/")
  );
}

function AppShellInner({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const search = useSearchParams();
  const router = useRouter();
  const focus = isFocusRoute(pathname);
  const fullBleed = isFullBleedRoute(pathname);
  const cameraFocus = (pathname === "/" || pathname === "/cameras") && Boolean(search.get("camera"));
  const [menuOpen, setMenuOpen] = useState(false);
  const { token, hub } = useAuth();
  const { cameras, loading: catalogLoading } = useCatalog();
  const { connectionStatus } = useEvents();
  const [systemLevel, setSystemLevel] = useState<HealthLevel>("ok");
  const [newEvents, setNewEvents] = useState(0);
  const [inProgressEvents, setInProgressEvents] = useState(0);
  const [newCriticalEvents, setNewCriticalEvents] = useState(0);

  /** First-run: empty catalog + setup not done → /setup (once). */
  useEffect(() => {
    if (catalogLoading) return;
    if (pathname === "/setup" || pathname?.startsWith("/login")) return;
    if (cameras.length > 0) return;
    if (isSetupComplete()) return;
    router.replace("/setup");
  }, [catalogLoading, cameras.length, pathname, router]);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const snap = await fetchSystemHealth(token, hub);
        if (!cancelled) setSystemLevel(snap.level);
      } catch {
        if (!cancelled) setSystemLevel("down");
      }
    })();
    const id = window.setInterval(() => {
      void fetchSystemHealth(token, hub).then((snap) => {
        if (!cancelled) setSystemLevel(snap.level);
      });
    }, 60_000);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [token, hub, cameras.length]);

  /** Server-backed event counters (exclude lab) — not derived from a limited WS buffer. */
  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    const load = async () => {
      try {
        const [counts, crit] = await Promise.all([
          api.events.counts(token, { exclude_lab: true }),
          api.events.counts(token, { exclude_lab: true, severity: "critical" }),
        ]);
        if (cancelled) return;
        setNewEvents(counts.by_state?.new ?? 0);
        setInProgressEvents(counts.by_state?.in_progress ?? 0);
        setNewCriticalEvents(crit.by_state?.new ?? 0);
      } catch {
        /* keep last */
      }
    };
    void load();
    const id = window.setInterval(() => void load(), 30_000);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [token, connectionStatus]);

  const { camerasOnline, camerasTotal } = useMemo(() => {
    const real = cameras.filter((c) => !isVirtualCamera(c));
    const list = real.length > 0 ? real : cameras;
    const online = list.filter((c) => {
      const ui = resolveCameraUiStatus({
        enabled: c.enabled,
        status: c.status,
      });
      return ui === "online" || ui === "ai_unavailable";
    }).length;
    return { camerasOnline: online, camerasTotal: list.length };
  }, [cameras]);

  if (focus) {
    return (
      <div className="ops-ambient flex h-dvh flex-col overflow-hidden" data-testid="focus-shell">
        <div className="min-h-0 flex-1 overflow-y-auto">{children}</div>
        <ToastHost />
      </div>
    );
  }

  return (
    <div className="ops-ambient flex h-dvh flex-col overflow-hidden" data-testid="ops-shell">
      <StatusBar
        systemLevel={systemLevel}
        newEvents={newEvents}
        inProgressEvents={inProgressEvents}
        newCriticalEvents={newCriticalEvents}
        camerasOnline={camerasOnline}
        camerasTotal={camerasTotal}
        connectionStatus={connectionStatus}
        onOpenMenu={() => setMenuOpen(true)}
      />
      <div className="flex min-h-0 flex-1 flex-row overflow-hidden" dir="ltr">
        <main
          className={
            fullBleed || cameraFocus
              ? "flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden"
              : "min-h-0 min-w-0 flex-1 overflow-y-auto px-4 pb-24 pt-3 md:pb-4"
          }
          data-testid="ops-main"
        >
          {children}
        </main>
        <NavRail />
      </div>
      <BottomNav />
      <DrawerMenu open={menuOpen} onClose={() => setMenuOpen(false)} />
      <ToastHost />
    </div>
  );
}

export function AppShell({ children }: { children: React.ReactNode }) {
  return (
    <Suspense
      fallback={
        <div className="ops-ambient flex h-dvh flex-col overflow-hidden" data-testid="ops-shell">
          {children}
        </div>
      }
    >
      <AppShellInner>{children}</AppShellInner>
    </Suspense>
  );
}
