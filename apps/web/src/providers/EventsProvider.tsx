"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { api } from "@/lib/api";
import { applyWsMessage, nextReconnectDelayMs } from "@/lib/events-realtime";
import type { EventItem, WsMessage } from "@/lib/types";
import { useAuth } from "@/providers/AuthProvider";
import { useToast } from "@/providers/ToastProvider";
import { t } from "@/i18n/he";

export type EventsConnectionStatus = "connecting" | "connected" | "disconnected";

type RealtimeHandler = (msg: WsMessage) => void;

type EventsContextValue = {
  events: EventItem[];
  loading: boolean;
  error: string | null;
  connectionStatus: EventsConnectionStatus;
  refresh: () => Promise<void>;
  prependEvent: (event: EventItem) => void;
  patchEvent: (id: string, patch: Partial<EventItem>) => void;
  subscribeRealtime: (handler: RealtimeHandler) => () => void;
};

const EventsContext = createContext<EventsContextValue | null>(null);

function closeSocketQuietly(ws: WebSocket) {
  ws.onopen = null;
  ws.onmessage = null;
  ws.onerror = null;
  ws.onclose = null;
  if (ws.readyState === WebSocket.OPEN) {
    ws.close();
    return;
  }
  if (ws.readyState === WebSocket.CONNECTING) {
    const finish = () => {
      try {
        ws.close();
      } catch {
        /* ignore */
      }
    };
    ws.addEventListener("open", finish, { once: true });
    ws.addEventListener("error", finish, { once: true });
  }
}

function revisionOf(e: EventItem): number {
  return typeof e.revision === "number" ? e.revision : 1;
}

export function EventsProvider({ children }: { children: React.ReactNode }) {
  const { token } = useAuth();
  const { showToast } = useToast();
  const [events, setEvents] = useState<EventItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [connectionStatus, setConnectionStatus] =
    useState<EventsConnectionStatus>("disconnected");
  const wsRef = useRef<WebSocket | null>(null);
  const backoffRef = useRef(1000);
  const mountedRef = useRef(true);
  const showToastRef = useRef(showToast);
  const applyRealtimeRef = useRef<(msg: WsMessage) => void>(() => undefined);
  const refreshRef = useRef<() => Promise<void>>(async () => undefined);
  const reconcileRef = useRef<() => Promise<void>>(async () => undefined);
  const listenersRef = useRef(new Set<RealtimeHandler>());
  const eventsRef = useRef<EventItem[]>([]);
  const lastCriticalToastAtRef = useRef(0);

  useEffect(() => {
    eventsRef.current = events;
  }, [events]);

  const refresh = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      const list = await api.events.list(token, { limit: 100, exclude_lab: false });
      setEvents(list);
    } catch (e) {
      setError(e instanceof Error ? e.message : t("errorLoad"));
    } finally {
      setLoading(false);
    }
  }, [token]);

  const reconcile = useCallback(async () => {
    if (!token) return;
    const known = eventsRef.current.slice(0, 200).map((e) => ({
      id: e.id,
      revision: revisionOf(e),
    }));
    const newest = eventsRef.current[0];
    try {
      const res = await api.events.reconcile(token, {
        since_created_at: newest?.created_at ?? null,
        since_id: newest?.id ?? null,
        known,
        limit: 200,
      });
      setEvents((prev) => {
        let next = [...prev];
        for (const incoming of res.events) {
          const { events: merged } = applyWsMessage(next, {
            type: prev.some((e) => e.id === incoming.id) ? "event.updated" : "event.created",
            event: incoming,
          });
          next = merged;
        }
        if (res.stale_ids.length > 0) {
          // Drop stale stubs; full page refresh will refill operational workspace separately.
          const stale = new Set(res.stale_ids);
          next = next.filter((e) => !stale.has(e.id));
        }
        return next;
      });
      // Beyond the initial page: also refresh so missed older-window updates are not assumed complete.
      await refresh();
    } catch {
      await refresh();
    }
  }, [token, refresh]);

  const prependEvent = useCallback((event: EventItem) => {
    setEvents((prev) => applyWsMessage(prev, { type: "event.created", event }).events);
  }, []);

  const applyRealtime = useCallback((msg: WsMessage) => {
    setEvents((prev) => applyWsMessage(prev, msg).events);
    for (const handler of listenersRef.current) {
      try {
        handler(msg);
      } catch {
        /* ignore subscriber errors */
      }
    }
  }, []);

  const patchEvent = useCallback((id: string, patch: Partial<EventItem>) => {
    setEvents((prev) => prev.map((e) => (e.id === id ? { ...e, ...patch } : e)));
  }, []);

  const subscribeRealtime = useCallback((handler: RealtimeHandler) => {
    listenersRef.current.add(handler);
    return () => {
      listenersRef.current.delete(handler);
    };
  }, []);

  useEffect(() => {
    showToastRef.current = showToast;
  }, [showToast]);

  useEffect(() => {
    applyRealtimeRef.current = applyRealtime;
  }, [applyRealtime]);

  useEffect(() => {
    refreshRef.current = refresh;
  }, [refresh]);

  useEffect(() => {
    reconcileRef.current = reconcile;
  }, [reconcile]);

  useEffect(() => {
    if (token) void refresh();
  }, [token, refresh]);

  useEffect(() => {
    mountedRef.current = true;
    if (!token) {
      setConnectionStatus("disconnected");
      return undefined;
    }

    let timer: number | undefined;
    setConnectionStatus("connecting");

    const connect = () => {
      if (!mountedRef.current || !token) return;
      setConnectionStatus("connecting");
      const ws = new WebSocket(api.wsEventsUrl(token));
      wsRef.current = ws;

      ws.onopen = () => {
        backoffRef.current = 1000;
        setConnectionStatus("connected");
        // REST reconciliation after reconnect — do not treat latest-100 alone as complete.
        void reconcileRef.current();
      };

      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data) as WsMessage;
          if (msg.type === "event.created" && msg.event) {
            applyRealtimeRef.current(msg);
            // Avoid toast spam: only rare critical alerts, rate-limited.
            if (msg.event.severity === "critical") {
              const now = Date.now();
              if (now - lastCriticalToastAtRef.current > 15_000) {
                lastCriticalToastAtRef.current = now;
                showToastRef.current(
                  `${t("toastCriticalEvent")}: ${msg.event.message_he ?? ""}`,
                  2800,
                );
              }
            }
          } else if (msg.type === "event.updated" && msg.event) {
            applyRealtimeRef.current(msg);
          }
        } catch {
          /* ignore malformed */
        }
      };

      ws.onclose = () => {
        if (!mountedRef.current) return;
        setConnectionStatus("disconnected");
        const delay = backoffRef.current;
        backoffRef.current = nextReconnectDelayMs(delay);
        timer = window.setTimeout(connect, delay);
      };
    };

    connect();

    return () => {
      mountedRef.current = false;
      if (timer) window.clearTimeout(timer);
      const ws = wsRef.current;
      wsRef.current = null;
      if (ws) closeSocketQuietly(ws);
      setConnectionStatus("disconnected");
    };
  }, [token]);

  const value = useMemo(
    () => ({
      events,
      loading,
      error,
      connectionStatus,
      refresh,
      prependEvent,
      patchEvent,
      subscribeRealtime,
    }),
    [events, loading, error, connectionStatus, refresh, prependEvent, patchEvent, subscribeRealtime],
  );

  return <EventsContext.Provider value={value}>{children}</EventsContext.Provider>;
}

export function useEvents() {
  const ctx = useContext(EventsContext);
  if (!ctx) throw new Error("useEvents outside provider");
  return ctx;
}
