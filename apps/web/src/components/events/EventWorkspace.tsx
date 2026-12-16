"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { EventCounters } from "@/components/events/EventCounters";
import { EventDetailView } from "@/components/events/EventDetailView";
import { EventFilters, type EventFilterModel } from "@/components/events/EventFilters";
import { EventQueue } from "@/components/events/EventQueue";
import { ErrorBlock, LoadingBlock } from "@/components/ui/StateBlock";
import { api } from "@/lib/api";
import {
  filtersHaveActiveConstraints,
  upsertFilteredEvents,
} from "@/lib/event-workspace";
import type { EventCounts, EventItem, User, WsMessage } from "@/lib/types";
import { useAuth } from "@/providers/AuthProvider";
import { useCatalog } from "@/providers/CatalogProvider";
import { useEvents } from "@/providers/EventsProvider";
import { t } from "@/i18n/he";

type Props = {
  /** When set, workspace is camera-scoped (no camera picker). */
  cameraId?: string;
  /**
   * Camera ops embed: queue only; parent navigates to detail via onSelectEvent.
   * Global /events uses split queue + detail.
   */
  mode?: "global" | "camera-queue";
  onSelectEvent?: (eventId: string) => void;
  selectedEventId?: string | null;
  /** Deep-link initial selection (e.g. /events?event=). */
  initialEventId?: string | null;
  /** Optional initial state filter from URL. */
  initialState?: string | null;
  labReturnTo?: string | null;
};

const PAGE_SIZE = 40;

export function EventWorkspace({
  cameraId,
  mode = "global",
  onSelectEvent,
  selectedEventId: controlledSelectedId,
  initialEventId = null,
  initialState = null,
  labReturnTo = null,
}: Props) {
  const { token, user } = useAuth();
  const { cameras, cameraName } = useCatalog();
  const { connectionStatus, subscribeRealtime, patchEvent } = useEvents();
  const [filters, setFilters] = useState<EventFilterModel>(() => ({
    camera_id: cameraId,
    state: initialState || undefined,
    exclude_lab: true,
    sort: "created_at",
    limit: PAGE_SIZE,
  }));
  const [events, setEvents] = useState<EventItem[]>([]);
  const [counts, setCounts] = useState<EventCounts | null>(null);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [internalSelected, setInternalSelected] = useState<string | null>(initialEventId);
  const [mobileShowDetail, setMobileShowDetail] = useState(Boolean(initialEventId));
  const [operators, setOperators] = useState<User[]>([]);
  const selectedId = controlledSelectedId ?? internalSelected;
  const filtersRef = useRef(filters);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const scrollPosRef = useRef(0);
  const prevConnection = useRef(connectionStatus);

  useEffect(() => {
    filtersRef.current = filters;
  }, [filters]);

  useEffect(() => {
    setFilters((prev) => ({ ...prev, camera_id: cameraId ?? prev.camera_id }));
  }, [cameraId]);

  const setSelected = useCallback(
    (id: string, opts?: { openMobile?: boolean }) => {
      if (controlledSelectedId === undefined) setInternalSelected(id);
      onSelectEvent?.(id);
      if (opts?.openMobile) setMobileShowDetail(true);
    },
    [controlledSelectedId, onSelectEvent],
  );

  const listParams = useMemo(() => {
    return {
      ...filters,
      camera_id: cameraId ?? filters.camera_id,
      exclude_lab: true as const,
      limit: PAGE_SIZE,
    };
  }, [filters, cameraId]);

  const refreshCounts = useCallback(async () => {
    if (!token) return;
    try {
      const c = await api.events.counts(token, {
        camera_id: listParams.camera_id,
        severity: listParams.severity,
        exclude_lab: true,
      });
      setCounts(c);
    } catch {
      /* keep previous */
    }
  }, [token, listParams.camera_id, listParams.severity]);

  const loadFirstPage = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      const page = await api.events.listPage(token, { ...listParams, cursor: undefined });
      setEvents(page.items);
      setNextCursor(page.next_cursor);
      setHasMore(page.has_more);
      await refreshCounts();
    } catch (e) {
      setError(e instanceof Error ? e.message : t("eventsLoadError"));
    } finally {
      setLoading(false);
    }
  }, [token, listParams, refreshCounts]);

  const loadMore = useCallback(async () => {
    if (!token || !nextCursor || loadingMore) return;
    setLoadingMore(true);
    try {
      const page = await api.events.listPage(token, { ...listParams, cursor: nextCursor });
      setEvents((prev) => {
        const seen = new Set(prev.map((e) => e.id));
        const merged = [...prev];
        for (const item of page.items) {
          if (!seen.has(item.id)) merged.push(item);
        }
        return merged;
      });
      setNextCursor(page.next_cursor);
      setHasMore(page.has_more);
    } catch (e) {
      setError(e instanceof Error ? e.message : t("eventsLoadError"));
    } finally {
      setLoadingMore(false);
    }
  }, [token, nextCursor, loadingMore, listParams]);

  useEffect(() => {
    void loadFirstPage();
  }, [loadFirstPage]);

  useEffect(() => {
    if (!token || !user) return;
    let cancelled = false;
    (async () => {
      try {
        const list = await api.users.list(token);
        if (!cancelled) setOperators(list);
      } catch {
        if (!cancelled) setOperators([]);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [token, user]);

  useEffect(() => {
    return subscribeRealtime((msg: WsMessage) => {
      if (!msg.event) return;
      if (msg.type !== "event.created" && msg.type !== "event.updated") return;
      setEvents((prev) => upsertFilteredEvents(prev, msg.event!, filtersRef.current));
      void refreshCounts();
    });
  }, [subscribeRealtime, refreshCounts]);

  useEffect(() => {
    const prev = prevConnection.current;
    prevConnection.current = connectionStatus;
    if (prev !== "connected" && connectionStatus === "connected") {
      void loadFirstPage();
    }
  }, [connectionStatus, loadFirstPage]);

  const operatorName = useCallback(
    (id: string | null | undefined) => {
      if (!id) return t("unassigned");
      return operators.find((o) => o.id === id)?.username ?? id;
    },
    [operators],
  );

  const filteredScope = filtersHaveActiveConstraints({
    ...listParams,
    state: undefined,
  });

  const connectionLabel =
    connectionStatus === "connected"
      ? t("connectionConnected")
      : connectionStatus === "connecting"
        ? t("connectionConnecting")
        : t("connectionDisconnected");

  if (!token) return <LoadingBlock />;

  const queueBody = (
    <>
      <EventCounters
        counts={counts}
        filtered={Boolean(listParams.camera_id || listParams.severity || filteredScope)}
        activeState={listParams.state ?? null}
        onSelectState={(state) => setFilters((f) => ({ ...f, state: state ?? undefined }))}
      />
      <EventFilters
        value={listParams}
        onChange={(next) => {
          setFilters({ ...next, camera_id: cameraId ?? next.camera_id, exclude_lab: true });
        }}
        cameras={cameras.map((c) => ({ id: c.id, name: c.name }))}
        operators={operators.map((o) => ({ id: o.id, username: o.username }))}
        hideCamera={Boolean(cameraId)}
        objectClasses={["person", "car", "truck", "bus", "motorcycle", "bicycle"]}
        currentUserId={user?.id ?? null}
      />
      <p className="text-[12px] text-ink-faint" data-testid="event-connection-status">
        {connectionLabel}
      </p>
      <div
        ref={scrollRef}
        className="min-h-0 flex-1 overflow-y-auto"
        onScroll={(e) => {
          scrollPosRef.current = e.currentTarget.scrollTop;
        }}
      >
        {error ? (
          <ErrorBlock message={error} onRetry={() => void loadFirstPage()} />
        ) : (
          <EventQueue
            events={events}
            selectedId={selectedId}
            onSelect={(id) => {
              scrollPosRef.current = scrollRef.current?.scrollTop ?? 0;
              if (mode === "camera-queue") {
                onSelectEvent?.(id);
                return;
              }
              setSelected(id, { openMobile: true });
            }}
            loading={loading}
            cameraName={cameraName}
            operatorName={operatorName}
            token={token}
            hasMore={hasMore}
            loadingMore={loadingMore}
            onLoadMore={() => void loadMore()}
          />
        )}
      </div>
    </>
  );

  if (mode === "camera-queue") {
    return (
      <div
        className="flex h-full min-h-0 flex-col gap-3"
        data-testid="event-workspace"
        data-scope="camera"
      >
        <div className="flex min-h-0 flex-1 flex-col gap-3" data-testid="event-workspace-queue">
          {queueBody}
        </div>
      </div>
    );
  }

  return (
    <div
      className="flex h-full min-h-0 flex-col overflow-hidden"
      data-testid="event-workspace"
      data-scope="global"
      dir="rtl"
    >
      <div className="cc-toolbar flex shrink-0 flex-wrap items-center justify-between gap-2 px-3 py-2">
        <div className="min-w-0">
          <h1 className="text-[15px] font-semibold text-ink">{t("eventWorkspace")}</h1>
          <p className="text-[13px] text-ink-muted">{t("eventsSubtitle")}</p>
        </div>
        {labReturnTo ? (
          <a
            href={labReturnTo}
            className="text-[11px] text-accent hover:underline"
          >
            {labReturnTo.includes("run=") ? t("backToVideoLabRun") : t("backToVideoLab")}
          </a>
        ) : null}
      </div>

      {/*
        Single tree for queue + detail (no duplicate React elements).
        Mobile: toggle panes. Desktop: RTL split — queue on the right, detail beside it.
      */}
      <div className="flex min-h-0 flex-1 flex-col md:flex-row-reverse">
        <aside
          className={`flex w-full shrink-0 flex-col gap-2 border-border p-2 md:w-[22rem] md:border-s xl:w-[28rem] ${
            mobileShowDetail ? "hidden md:flex" : "flex"
          }`}
          data-testid="event-workspace-queue"
        >
          {queueBody}
        </aside>

        <section
          className={`min-h-0 min-w-0 flex-1 overflow-y-auto p-2 ${
            mobileShowDetail ? "flex flex-col" : "hidden md:flex md:flex-col"
          }`}
          data-testid="event-workspace-detail"
        >
          {selectedId ? (
            <EventDetailView
              eventId={selectedId}
              variant="workspace"
              returnTo={labReturnTo}
              onBack={() => {
                setMobileShowDetail(false);
                requestAnimationFrame(() => {
                  if (scrollRef.current) scrollRef.current.scrollTop = scrollPosRef.current;
                });
              }}
              onEventChange={(ev) => {
                setEvents((prev) => upsertFilteredEvents(prev, ev, filtersRef.current));
                patchEvent(ev.id, ev);
                void refreshCounts();
              }}
            />
          ) : (
            <div
              className="flex flex-1 items-center justify-center border border-dashed border-border p-8 text-center text-sm text-ink-muted"
              data-testid="event-workspace-empty-detail"
            >
              {t("eventSelectHint")}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
