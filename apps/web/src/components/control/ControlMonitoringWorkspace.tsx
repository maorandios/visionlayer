"use client";

import Link from "next/link";
import { Plus } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { AlertEvidencePanel } from "@/components/control/AlertEvidencePanel";
import { LiveAnalyticsPanel } from "@/components/control/LiveAnalyticsPanel";
import { ExperienceAlerts } from "@/components/experience/ExperienceAlerts";
import { FocusContextPanel } from "@/components/experience/FocusContextPanel";
import { GeometryHostContext } from "@/components/experience/geometry-host";
import {
  ExperienceStage,
  type CameraAvailability,
  type GridLayout,
  type WorkspaceMode,
} from "@/components/experience/ExperienceStage";
import { useAmbientStill } from "@/components/experience/use-ambient-still";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { EmptyBlock, ErrorBlock, LoadingBlock } from "@/components/ui/StateBlock";
import { t } from "@/i18n/he";
import { api } from "@/lib/api";
import { EXPERIENCE_SELECT_CAMERA } from "@/lib/experience-select";
import { isFreshLive, mergeAlerts, pickLiveCamera, type FeedSeverity, type LiveCandidate } from "@/lib/live-intelligence";
import type { Camera, EventItem, Line, WsMessage, Zone } from "@/lib/types";
import { useLiveCamera } from "@/lib/use-live-camera";
import { layoutCellCount, loadPinnedCameras, loadSpatialOverlays, savePinnedCameras, saveSpatialOverlays } from "@/lib/workspace-prefs";
import { useAuth } from "@/providers/AuthProvider";
import { isVirtualCamera, useCatalog } from "@/providers/CatalogProvider";
import { useEvents } from "@/providers/EventsProvider";

/**
 * Main monitoring screen: camera overview or one focused camera, plus the alert column.
 * Evidence inspection does not replace the camera the operator is watching.
 */
export function ControlMonitoringWorkspace() {
  const { token } = useAuth();
  const { cameraName } = useCatalog();
  const { connectionStatus, subscribeRealtime } = useEvents();

  const [cameras, setCameras] = useState<Camera[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [mode, setMode] = useState<WorkspaceMode>("overview");
  const [layout, setLayout] = useState<GridLayout>("2x2");
  const [page, setPage] = useState(0);
  const [pinned, setPinned] = useState<string[]>([]);
  const [spatialOn, setSpatialOn] = useState(true);
  const [detectionsOn, setDetectionsOn] = useState(true);
  const [onlyCameraAlerts, setOnlyCameraAlerts] = useState(false);
  const [events, setEvents] = useState<EventItem[]>([]);
  const [feedSeverity, setFeedSeverity] = useState<FeedSeverity>("all");
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [evidenceId, setEvidenceId] = useState<string | null>(null);
  const [geom, setGeom] = useState<Record<string, { zones: Zone[]; lines: Line[] }>>({});
  const [availability, setAvailability] = useState<Record<string, CameraAvailability>>({});
  const userPicked = useRef(false);

  useEffect(() => {
    setPinned(loadPinnedCameras());
    setSpatialOn(loadSpatialOverlays(true));
  }, []);

  const loadCameras = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      setCameras(await api.cameras.list(token));
    } catch {
      setError(t("dataLoadError"));
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void loadCameras();
  }, [loadCameras]);

  const displayCameras = useMemo(() => {
    const real = cameras.filter((camera) => !isVirtualCamera(camera));
    const list = real.length > 0 ? real : cameras;
    return [...list].sort((a, b) => Number(b.enabled) - Number(a.enabled) || a.name.localeCompare(b.name, "he"));
  }, [cameras]);

  const cameraKey = displayCameras.map((camera) => `${camera.id}:${camera.enabled}`).join(",");

  useEffect(() => {
    if (!token || !cameraKey) return;
    let cancelled = false;
    const rows = cameraKey.split(",").map((entry) => {
      const [id, enabled] = entry.split(":");
      return { id: id ?? "", enabled: enabled === "true" };
    });
    const probe = async () => {
      const next: Record<string, CameraAvailability> = {};
      const candidates: LiveCandidate[] = [];
      await Promise.all(
        rows.map(async (row) => {
          if (!row.enabled) {
            next[row.id] = { enabled: false, connection: "disabled", running: false, frameAgeSec: null, probe: "ok" };
            return;
          }
          try {
            const live = await api.cameras.liveStatus(token, row.id);
            next[row.id] = {
              enabled: true,
              connection: live.connection_state,
              running: live.running,
              frameAgeSec: live.frame_age_sec ?? null,
              probe: "ok",
            };
            candidates.push({
              id: row.id,
              enabled: true,
              connection: live.connection_state,
              running: live.running,
              frameAgeSec: live.frame_age_sec ?? null,
            });
          } catch {
            next[row.id] = { enabled: true, connection: null, running: false, frameAgeSec: null, probe: "failed" };
          }
        }),
      );
      if (cancelled) return;
      setAvailability(next);
      const fresh = pickLiveCamera(candidates);
      if (!userPicked.current) {
        setSelectedId((current) => fresh ?? current ?? rows.find((row) => row.enabled)?.id ?? rows[0]?.id ?? null);
      }
    };
    void probe();
    const timer = window.setInterval(() => void probe(), 15_000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [token, cameraKey]);

  const openCameraRef = useRef<(id: string) => void>(() => undefined);
  const [editing, setEditing] = useState(false);
  const [geometryHost, setGeometryHost] = useState<HTMLDivElement | null>(null);
  const [canvasRevision, setCanvasRevision] = useState(0);
  const [pendingLeave, setPendingLeave] = useState<string | "overview" | null>(null);
  const editingRef = useRef(false);
  editingRef.current = editing;

  useEffect(() => {
    const onPick = (event: Event) => {
      const id = (event as CustomEvent<string>).detail;
      if (id) openCameraRef.current(id);
    };
    window.addEventListener(EXPERIENCE_SELECT_CAMERA, onPick);
    return () => window.removeEventListener(EXPERIENCE_SELECT_CAMERA, onPick);
  }, []);

  const orderedCameras = useMemo(() => {
    const pin = new Set(pinned);
    return [...displayCameras].sort((a, b) => Number(pin.has(b.id)) - Number(pin.has(a.id)));
  }, [displayCameras, pinned]);
  const pageCount = Math.max(1, Math.ceil(orderedCameras.length / layoutCellCount(layout)));
  const safePage = Math.min(page, pageCount - 1);

  const live = useLiveCamera(mode === "focus" ? selectedId : null, detectionsOn);

  const ambient = useAmbientStill(selectedId, live.frameUrl);

  const loadFeed = useCallback(
    async (mode: "replace" | "merge") => {
      if (!token) return;
      try {
        const page = await api.events.listPage(token, {
          exclude_lab: true,
          limit: 40,
          sort: "created_at",
          severity: feedSeverity === "all" ? undefined : feedSeverity,
        });
        setEvents((prev) => mergeAlerts(mode === "merge" ? prev : [], page.items));
        setNextCursor(page.next_cursor);
        setHasMore(page.has_more);
      } catch {
        /* keep the last page */
      }
    },
    [token, feedSeverity],
  );

  useEffect(() => {
    void loadFeed("replace");
  }, [loadFeed]);

  useEffect(() => {
    return subscribeRealtime((msg: WsMessage) => {
      if (!msg.event) return;
      if (msg.type !== "event.created" && msg.type !== "event.updated") return;
      if (msg.event.source_analysis_run_id) return;
      if (feedSeverity !== "all" && msg.event.severity !== feedSeverity) return;
      setEvents((prev) => mergeAlerts(prev, [msg.event!]));
    });
  }, [subscribeRealtime, feedSeverity]);

  const loadFeedRef = useRef(loadFeed);
  useEffect(() => {
    loadFeedRef.current = loadFeed;
  }, [loadFeed]);

  useEffect(() => {
    if (connectionStatus === "connected") void loadFeedRef.current("merge");
  }, [connectionStatus]);

  const loadMore = async () => {
    if (!token || !nextCursor || loadingMore) return;
    setLoadingMore(true);
    try {
      const page = await api.events.listPage(token, {
        exclude_lab: true,
        limit: 40,
        sort: "created_at",
        cursor: nextCursor,
        severity: feedSeverity === "all" ? undefined : feedSeverity,
      });
      setEvents((prev) => mergeAlerts(prev, page.items, 160));
      setNextCursor(page.next_cursor);
      setHasMore(page.has_more);
    } finally {
      setLoadingMore(false);
    }
  };

  useEffect(() => {
    if (!token || !cameraKey) return;
    let cancelled = false;
    const ids = cameraKey.split(",").map((entry) => entry.split(":")[0] ?? "").filter(Boolean);
    (async () => {
      const entries = await Promise.all(
        ids.map(async (id) => {
          try {
            const [zones, lines] = await Promise.all([api.zones.listForCamera(token, id), api.lines.listForCamera(token, id)]);
            return [id, { zones, lines }] as const;
          } catch {
            return [id, { zones: [] as Zone[], lines: [] as Line[] }] as const;
          }
        }),
      );
      if (!cancelled) setGeom(Object.fromEntries(entries));
    })();
    return () => {
      cancelled = true;
    };
  }, [token, cameraKey]);

  const openCamera = (id: string) => {
    if (mode === "focus" && editingRef.current && id !== selectedId) {
      setPendingLeave(id);
      return;
    }
    userPicked.current = true;
    setSelectedId(id);
    setMode("focus");
    setOnlyCameraAlerts(false);
  };
  openCameraRef.current = openCamera;

  const togglePin = (id: string) => {
    setPinned((current) => {
      const next = current.includes(id) ? current.filter((item) => item !== id) : [...current, id];
      savePinnedCameras(next);
      return next;
    });
  };

  const alerts = (
    <aside className="flex h-full min-h-0 w-[clamp(391px,27.6vw,460px)] shrink-0 flex-col py-3 pe-3">
      <div className="min-h-0 flex-1 overflow-hidden rounded-[12px] bg-[#141718]/80">
        {evidenceId ? (
          <div className="vl-rise h-full min-h-0">
            <AlertEvidencePanel
              eventId={evidenceId}
              onBack={() => setEvidenceId(null)}
              onOpenLive={(cameraId) => {
                userPicked.current = true;
                setSelectedId(cameraId);
                setMode("focus");
                setOnlyCameraAlerts(false);
                setEvidenceId(null);
              }}
            />
          </div>
        ) : (
          <ExperienceAlerts
            events={events}
            cameraName={cameraName}
            severity={feedSeverity}
            onSeverity={setFeedSeverity}
            onOpen={(id) => setEvidenceId(id)}
            hasMore={hasMore}
            loadingMore={loadingMore}
            onLoadMore={() => void loadMore()}
            focusCamera={mode === "focus" && selectedId ? { id: selectedId, name: cameraName(selectedId) } : null}
            onlyCamera={onlyCameraAlerts}
            onOnlyCamera={setOnlyCameraAlerts}
          />
        )}
      </div>
    </aside>
  );

  let stage: ReactNode;
  if (loading && cameras.length === 0) stage = <LoadingBlock />;
  else if (error) stage = <ErrorBlock message={error} onRetry={loadCameras} />;
  else if (displayCameras.length === 0) {
    stage = (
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
  } else {
    stage = (
      <>
        <ExperienceStage
          cameras={orderedCameras}
          selectedId={selectedId}
          availability={availability}
          geom={geom}
          pinned={pinned}
          mode={mode}
          layout={layout}
          page={safePage}
          pageCount={pageCount}
          liveStatus={live.status}
          frameUrl={live.frameUrl}
          detectionsOn={detectionsOn}
          spatialOn={spatialOn}
          onOpen={openCamera}
          editing={editing}
          onGeometryHost={setGeometryHost}
          onBack={() => {
            if (editingRef.current) setPendingLeave("overview");
            else setMode("overview");
          }}
          onLayout={(next) => {
            setLayout(next);
            setPage(0);
          }}
          onPage={setPage}
          onTogglePin={togglePin}
          onToggleDetections={() => setDetectionsOn((value) => !value)}
          onToggleSpatial={() => {
            const next = !spatialOn;
            setSpatialOn(next);
            saveSpatialOverlays(next);
          }}
        />
        {mode === "focus" && selectedId && !editing ? (
          <div className="pointer-events-none absolute inset-x-0 bottom-0 z-20 bg-gradient-to-t from-[#0B0D0E] via-[#0B0D0E]/85 to-transparent px-3 pb-3 pt-12">
            <div className="pointer-events-auto">
              <LiveAnalyticsPanel
                variant="experience"
                scopedCameraId={selectedId}
                cameraIds={[selectedId]}
                cameraName={cameraName}
                cameraEnabled={(id) => displayCameras.find((camera) => camera.id === id)?.enabled !== false}
                cameraFresh={(id) => (id === selectedId ? isFreshLive(live.status, Boolean(live.frameUrl)) : false)}
                canvasRevision={canvasRevision}
                suppressed={editing}
              />
            </div>
          </div>
        ) : null}
      </>
    );
  }

  return (
    <GeometryHostContext.Provider value={geometryHost}>
    <div className="flex h-full min-h-0 overflow-hidden" data-testid="control-workspace" dir="ltr">
      <div className="relative flex min-h-0 min-w-0 flex-1 flex-col">
        {ambient ? (
          <div className="pointer-events-none absolute inset-0 overflow-hidden" aria-hidden data-testid="ambient-background">
            {/* Still sampled every few seconds — not a second video decoder. */}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={ambient} alt="" className="h-full w-full scale-110 object-cover opacity-25" style={{ filter: "blur(52px) saturate(0.12) brightness(0.55)" }} />
            <div className="absolute inset-0 bg-[#0B0D0E]/90" />
          </div>
        ) : null}
        <div className="relative flex min-h-0 flex-1 flex-col p-3">{stage}</div>
      </div>
      {mode === "focus" && selectedId ? (
        <FocusContextPanel
          cameraId={selectedId}
          cameraName={cameraName(selectedId)}
          events={events}
          severity={feedSeverity}
          onSeverity={setFeedSeverity}
          hasMore={hasMore}
          loadingMore={loadingMore}
          onLoadMore={() => void loadMore()}
          onEditingChange={setEditing}
          onCanvasChange={() => setCanvasRevision((value) => value + 1)}
        />
      ) : (
        alerts
      )}
      <ConfirmDialog
        open={pendingLeave !== null}
        title="לצאת בלי לשמור?"
        description="הטיוטה תבוטל. חוקים ומדדים פעילים לא ישתנו."
        confirmLabel="יציאה"
        onCancel={() => setPendingLeave(null)}
        onConfirm={() => {
          const next = pendingLeave;
          setPendingLeave(null);
          setEditing(false);
          if (next === "overview") setMode("overview");
          else if (next) {
            userPicked.current = true;
            setSelectedId(next);
            setMode("focus");
          }
        }}
      />
    </div>
    </GeometryHostContext.Provider>
  );
}
