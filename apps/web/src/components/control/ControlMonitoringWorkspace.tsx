"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { Maximize2, Plus } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { OperationalStatusStrip } from "@/components/control/OperationalStatusStrip";
import { VideoWallTile } from "@/components/control/VideoWallTile";
import { EventQueue } from "@/components/events/EventQueue";
import { Button } from "@/components/ui/Button";
import { EmptyBlock, ErrorBlock, LoadingBlock } from "@/components/ui/StateBlock";
import { t } from "@/i18n/he";
import { api } from "@/lib/api";
import { resolveCameraUiStatus } from "@/lib/camera-status";
import { upsertFilteredEvents } from "@/lib/event-workspace";
import {
  layoutCellCount,
  layoutGridClass,
  loadQueueWidth,
  loadWallLayout,
  saveQueueWidth,
  saveWallLayout,
  type VideoWallLayout,
} from "@/lib/workspace-prefs";
import type { Camera, EventCounts, EventItem, WsMessage } from "@/lib/types";
import { useAuth } from "@/providers/AuthProvider";
import { isVirtualCamera, useCatalog } from "@/providers/CatalogProvider";
import { useEvents } from "@/providers/EventsProvider";

const LAYOUTS: { id: VideoWallLayout; label: string }[] = [
  { id: "1", label: "1" },
  { id: "2x2", label: "2×2" },
  { id: "3x3", label: "3×3" },
  { id: "4x4", label: "4×4" },
];

/**
 * Primary operator workspace — situational awareness:
 * status strip · video wall · live event queue (does not steal selection on new alerts).
 */
export function ControlMonitoringWorkspace() {
  const router = useRouter();
  const { token } = useAuth();
  const { cameraName } = useCatalog();
  const { connectionStatus, subscribeRealtime } = useEvents();

  const [cameras, setCameras] = useState<Camera[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [layout, setLayout] = useState<VideoWallLayout>("2x2");
  const [selectedCameraId, setSelectedCameraId] = useState<string | null>(null);
  const [enlargedId, setEnlargedId] = useState<string | null>(null);
  const [prevLayout, setPrevLayout] = useState<VideoWallLayout | null>(null);
  const [counts, setCounts] = useState<EventCounts | null>(null);
  const [newCritical, setNewCritical] = useState(0);
  const [events, setEvents] = useState<EventItem[]>([]);
  const [selectedEventId, setSelectedEventId] = useState<string | null>(null);
  const [queueWidth, setQueueWidth] = useState(320);
  const [criticalByCamera, setCriticalByCamera] = useState<Record<string, boolean>>({});

  useEffect(() => {
    setLayout(loadWallLayout("2x2"));
    setQueueWidth(loadQueueWidth(320));
  }, []);

  const loadCameras = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      const cams = await api.cameras.list(token);
      setCameras(cams);
      if (!selectedCameraId && cams.length > 0) {
        const real = cams.filter((c) => !isVirtualCamera(c));
        const pool = real.length > 0 ? real : cams;
        const preferred =
          pool.find((c) => {
            const ui = resolveCameraUiStatus({ enabled: c.enabled, status: c.status });
            return ui === "online";
          }) ?? pool[0];
        setSelectedCameraId(preferred.id);
      }
    } catch {
      setError(t("dataLoadError"));
    } finally {
      setLoading(false);
    }
  }, [token, selectedCameraId]);

  useEffect(() => {
    void loadCameras();
  }, [loadCameras]);

  const refreshOpsData = useCallback(async () => {
    if (!token) return;
    try {
      const [c, crit, page] = await Promise.all([
        api.events.counts(token, { exclude_lab: true }),
        api.events.counts(token, { exclude_lab: true, severity: "critical" }),
        api.events.listPage(token, {
          exclude_lab: true,
          limit: 40,
          sort: "created_at",
        }),
      ]);
      setCounts(c);
      setNewCritical(crit.by_state?.new ?? 0);
      setEvents(page.items);
      const map: Record<string, boolean> = {};
      for (const ev of page.items) {
        if (ev.severity === "critical" && (ev.state === "new" || ev.state === "in_progress")) {
          map[ev.camera_id] = true;
        }
      }
      setCriticalByCamera(map);
    } catch {
      /* keep previous */
    }
  }, [token]);

  useEffect(() => {
    void refreshOpsData();
  }, [refreshOpsData]);

  useEffect(() => {
    return subscribeRealtime((msg: WsMessage) => {
      if (!msg.event) return;
      if (msg.type !== "event.created" && msg.type !== "event.updated") return;
      // Upsert into queue without changing selectedEventId / selectedCameraId.
      setEvents((prev) =>
        upsertFilteredEvents(prev, msg.event!, { exclude_lab: true, limit: 40 }),
      );
      void refreshOpsData();
    });
  }, [subscribeRealtime, refreshOpsData]);

  useEffect(() => {
    if (connectionStatus === "connected") void refreshOpsData();
  }, [connectionStatus, refreshOpsData]);

  const displayCameras = useMemo(() => {
    const real = cameras.filter((c) => !isVirtualCamera(c));
    const list = real.length > 0 ? real : cameras;
    return list;
  }, [cameras]);

  const { online, unavailable, disabled } = useMemo(() => {
    let ok = 0;
    let down = 0;
    let off = 0;
    for (const c of displayCameras) {
      const ui = resolveCameraUiStatus({ enabled: c.enabled, status: c.status });
      if (ui === "online" || ui === "ai_unavailable") ok += 1;
      else if (ui === "disabled") off += 1;
      else down += 1; // offline / source_error / connecting — not intentional disable
    }
    return { online: ok, unavailable: down, disabled: off };
  }, [displayCameras]);

  const wallCameras = useMemo(() => {
    const n = layoutCellCount(enlargedId ? "1" : layout);
    const ordered = [...displayCameras];
    if (selectedCameraId) {
      const idx = ordered.findIndex((c) => c.id === selectedCameraId);
      if (idx > 0) {
        const [sel] = ordered.splice(idx, 1);
        ordered.unshift(sel);
      }
    }
    return ordered.slice(0, n);
  }, [displayCameras, layout, selectedCameraId, enlargedId]);

  const applyLayout = (next: VideoWallLayout) => {
    setEnlargedId(null);
    setPrevLayout(null);
    setLayout(next);
    saveWallLayout(next);
  };

  const enlarge = (id: string) => {
    setPrevLayout(layout);
    setEnlargedId(id);
    setSelectedCameraId(id);
    setLayout("1");
  };

  const exitEnlarge = () => {
    const restore = prevLayout ?? "2x2";
    setEnlargedId(null);
    setPrevLayout(null);
    setLayout(restore);
    saveWallLayout(restore);
  };

  const openCameraWorkspace = (id: string) => {
    router.push(`/?camera=${encodeURIComponent(id)}`);
  };

  if (loading && cameras.length === 0) return <LoadingBlock />;
  if (error) return <ErrorBlock message={error} onRetry={loadCameras} />;

  if (displayCameras.length === 0) {
    return (
      <div className="flex h-full items-center justify-center p-6" data-testid="control-empty">
        <EmptyBlock
          message={t("opsEmptyTitle")}
          hint={t("opsEmptyBody")}
          action={
            <Link href="/cameras/new">
              <Button data-testid="control-empty-add">
                <Plus className="h-4 w-4" aria-hidden />
                {t("cameraAddCta")}
              </Button>
            </Link>
          }
        />
      </div>
    );
  }

  const activeLayout = enlargedId ? "1" : layout;

  return (
    <div
      className="flex h-full min-h-0 flex-col gap-0 overflow-hidden"
      data-testid="control-workspace"
      dir="rtl"
    >
      <div className="shrink-0 border-b border-border bg-header px-2 py-2 sm:px-3">
        <OperationalStatusStrip
          camerasOnline={online}
          camerasUnavailable={unavailable}
          camerasDisabled={disabled}
          counts={counts}
          newCritical={newCritical}
        />
      </div>

      <div className="flex min-h-0 flex-1 flex-row-reverse overflow-hidden" dir="ltr">
        {/* Event queue — physical right (beside nav rail) */}
        <aside
          className="hidden h-full shrink-0 flex-col border-s border-border bg-surface md:flex"
          style={{ width: queueWidth }}
          data-testid="control-event-queue"
          dir="rtl"
        >
          <div className="cc-toolbar flex items-center justify-between px-2.5 py-2">
            <span className="text-[13px] font-medium text-ink">{t("controlLiveQueue")}</span>
            <Link href="/events" className="text-[12px] text-accent hover:underline">
              {t("controlOpenEvents")}
            </Link>
          </div>
          <div className="min-h-0 flex-1 overflow-hidden p-1.5">
            {!token ? (
              <LoadingBlock />
            ) : (
              <EventQueue
                events={events}
                selectedId={selectedEventId}
                onSelect={(id) => {
                  setSelectedEventId(id);
                  router.push(`/events?event=${encodeURIComponent(id)}`);
                }}
                cameraName={cameraName}
                token={token}
                emptyMessage={t("controlQueueEmpty")}
              />
            )}
          </div>
          <div
            className="h-1 cursor-col-resize bg-border hover:bg-accent/40"
            role="separator"
            aria-orientation="vertical"
            title={t("controlResizeQueue")}
            onMouseDown={(e) => {
              e.preventDefault();
              const startX = e.clientX;
              const startW = queueWidth;
              const onMove = (ev: MouseEvent) => {
                // LTR row-reverse: dragging left grows the queue.
                const next = Math.min(480, Math.max(240, startW + (startX - ev.clientX)));
                setQueueWidth(next);
              };
              const onUp = () => {
                window.removeEventListener("mousemove", onMove);
                window.removeEventListener("mouseup", onUp);
                setQueueWidth((w) => {
                  saveQueueWidth(w);
                  return w;
                });
              };
              window.addEventListener("mousemove", onMove);
              window.addEventListener("mouseup", onUp);
            }}
          />
        </aside>

        {/* Video wall */}
        <section className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden" data-testid="video-wall">
          <div className="cc-toolbar flex flex-wrap items-center gap-2 px-2.5 py-2" dir="rtl">
            <span className="text-[13px] text-ink-muted">{t("controlWallLayout")}</span>
            <div className="flex items-center gap-1">
              {LAYOUTS.map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  data-testid={`wall-layout-${opt.id}`}
                  aria-pressed={layout === opt.id && !enlargedId}
                  onClick={() => applyLayout(opt.id)}
                  className={`min-h-8 rounded-sm border px-2.5 text-[13px] ${
                    layout === opt.id && !enlargedId
                      ? "border-accent bg-accent-soft text-accent"
                      : "border-border text-ink-muted hover:bg-white/5"
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
            {enlargedId ? (
              <button
                type="button"
                className="ms-auto rounded-sm border border-border px-2.5 py-1 text-[13px] text-ink-muted hover:bg-white/5"
                data-testid="wall-exit-enlarge"
                onClick={exitEnlarge}
              >
                {t("controlExitEnlarge")}
              </button>
            ) : selectedCameraId ? (
              <button
                type="button"
                className="ms-auto inline-flex items-center gap-1 rounded-sm border border-border px-2.5 py-1 text-[13px] text-ink-muted hover:bg-white/5"
                data-testid="wall-open-camera"
                onClick={() => openCameraWorkspace(selectedCameraId)}
              >
                <Maximize2 className="h-3.5 w-3.5" aria-hidden />
                {t("controlOpenCamera")}
              </button>
            ) : null}
            <p className="w-full text-[12px] text-ink-faint md:w-auto md:ms-2">
              {t("controlLayoutHint")}
            </p>
          </div>

          <div
            className={`grid min-h-0 flex-1 gap-px bg-border p-px ${layoutGridClass(activeLayout)}`}
            data-testid="video-wall-grid"
            data-layout={activeLayout}
          >
            {wallCameras.map((cam) => (
              <VideoWallTile
                key={cam.id}
                camera={cam}
                selected={cam.id === selectedCameraId}
                hasCritical={Boolean(criticalByCamera[cam.id])}
                onSelect={() => setSelectedCameraId(cam.id)}
                onEnlarge={() => enlarge(cam.id)}
              />
            ))}
            {Array.from({ length: Math.max(0, layoutCellCount(activeLayout) - wallCameras.length) }).map(
              (_, i) => (
                <div
                  key={`empty-${i}`}
                  className="bg-canvas"
                  data-testid="video-wall-empty-slot"
                  aria-hidden
                />
              ),
            )}
          </div>
        </section>
      </div>

      {/* Mobile: compact queue link */}
      <div className="border-t border-border bg-muted px-2 py-2 md:hidden" dir="rtl">
        <Link
          href="/events"
          className="flex items-center justify-between rounded-sm border border-border px-3 py-2 text-sm text-ink"
        >
          <span>{t("controlLiveQueue")}</span>
          <span className="text-xs text-ink-muted">
            {(counts?.by_state?.new ?? 0) + (counts?.by_state?.in_progress ?? 0)} {t("eventsShort")}
          </span>
        </Link>
      </div>
    </div>
  );
}
