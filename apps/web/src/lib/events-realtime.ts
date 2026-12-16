import type { EventItem, WsMessage } from "@/lib/types";

function revisionOf(e: EventItem): number {
  return typeof e.revision === "number" ? e.revision : 1;
}

/** Apply a WebSocket payload to the in-memory events list (dedupe / revision-aware). */
export function applyWsMessage(
  events: EventItem[],
  msg: WsMessage,
): { events: EventItem[]; created?: EventItem; updated?: EventItem } {
  if (!msg.event) {
    return { events };
  }
  if (msg.type === "event.created") {
    if (events.some((e) => e.id === msg.event!.id)) {
      return { events };
    }
    return { events: [msg.event, ...events], created: msg.event };
  }
  if (msg.type === "event.updated") {
    const incoming = msg.event;
    const idx = events.findIndex((e) => e.id === incoming.id);
    if (idx < 0) {
      // Unknown id — prepend so operators see assignment/resolution without full refresh.
      return { events: [incoming, ...events], updated: incoming };
    }
    const current = events[idx]!;
    if (revisionOf(incoming) < revisionOf(current)) {
      return { events }; // stale update
    }
    const next = [...events];
    next[idx] = { ...current, ...incoming };
    return { events: next, updated: incoming };
  }
  return { events };
}

export function nextReconnectDelayMs(currentMs: number, maxMs = 30_000): number {
  return Math.min(currentMs * 2, maxMs);
}
