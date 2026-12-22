/**
 * Pure helpers for the live intelligence workspace.
 * No incident workflow, no invented metrics.
 */

import { instantMs } from "@/lib/time";
import type { EventItem } from "@/lib/types";
import {
  layoutCellCount,
  layoutGridClass,
  type AlertWindowId,
  type DisplayMode,
  type VideoWallLayout,
} from "@/lib/workspace-prefs";

export type { AlertWindowId, DisplayMode };
export type FeedSeverity = "all" | "critical" | "warning" | "info";

export const ALERT_FEED_CAP = 80;
export const SMART_RECENT_MS = 15 * 60 * 1000;

export type AlertRef = {
  id: string;
  camera_id: string;
  severity: string;
  created_at: string;
  title: string;
};

export type DynamicAssignment = {
  cameraId: string;
  since: number;
  eventId: string;
  reason: string;
};

export function alertWindowMs(id: AlertWindowId): number {
  if (id === "15m") return 15 * 60 * 1000;
  if (id === "1h") return 60 * 60 * 1000;
  return 24 * 60 * 60 * 1000;
}

export function alertWindowStartIso(id: AlertWindowId, now = Date.now()): string {
  return new Date(now - alertWindowMs(id)).toISOString();
}

export function severityRank(severity: string | null | undefined): number {
  if (severity === "critical") return 0;
  if (severity === "warning") return 1;
  if (severity === "info") return 2;
  return 3;
}

export function feedSeverityLabel(severity: string | null | undefined): string {
  if (severity === "critical") return "קריטי";
  if (severity === "warning") return "אזהרה";
  if (severity === "info") return "מידע";
  return "—";
}

/** Newest-first merge. Dedupes by id, keeps the higher revision, drops oldest past the cap. */
export function mergeAlerts(prev: EventItem[], incoming: EventItem[], cap = ALERT_FEED_CAP): EventItem[] {
  const map = new Map<string, EventItem>();
  for (const event of [...incoming, ...prev]) {
    if (event.source_analysis_run_id) continue;
    const existing = map.get(event.id);
    if (!existing) {
      map.set(event.id, event);
      continue;
    }
    const nextRev = event.revision ?? 0;
    const prevRev = existing.revision ?? 0;
    if (nextRev >= prevRev) map.set(event.id, event);
  }
  return [...map.values()]
    .sort((a, b) => {
      const delta = instantMs(b.created_at) - instantMs(a.created_at);
      if (delta !== 0) return delta;
      return a.id < b.id ? 1 : -1;
    })
    .slice(0, cap);
}

export function wallPresentation(
  cameraCount: number,
  requested: VideoWallLayout,
): { className: string; slots: number; fillEmpty: boolean } {
  if (cameraCount <= 1) {
    return { className: "grid-cols-1 grid-rows-1", slots: cameraCount, fillEmpty: false };
  }
  // One or two cameras never sit in a wall of empty tiles.
  if (cameraCount === 2) {
    return { className: "grid-cols-2 grid-rows-1", slots: 2, fillEmpty: false };
  }
  const cells = layoutCellCount(requested);
  return {
    className: layoutGridClass(requested),
    slots: cells,
    fillEmpty: cells > cameraCount,
  };
}

function bestRecentAlert(alerts: AlertRef[], now: number): Map<string, AlertRef> {
  const cutoff = now - SMART_RECENT_MS;
  const best = new Map<string, AlertRef>();
  for (const alert of alerts) {
    const at = instantMs(alert.created_at);
    if (!Number.isFinite(at) || at < cutoff) continue;
    const current = best.get(alert.camera_id);
    if (!current) {
      best.set(alert.camera_id, alert);
      continue;
    }
    const rankDelta = severityRank(alert.severity) - severityRank(current.severity);
    if (rankDelta < 0 || (rankDelta === 0 && at > instantMs(current.created_at))) {
      best.set(alert.camera_id, alert);
    }
  }
  return best;
}

function reasonFor(alert: AlertRef): string {
  return `התראה אחרונה: ${alert.title}`;
}

/**
 * Pinned cameras stay fixed. Dynamic slots follow recent alerts, held so tiles
 * do not flicker. A new critical alert may replace a non-critical held camera.
 * With no recent alerts the remaining slots stay on the stable camera order.
 */
export function selectWallCameras(opts: {
  cameraIds: string[];
  pinnedIds: string[];
  alerts: AlertRef[];
  slotCount: number;
  smart: boolean;
  paused: boolean;
  holdMs: number;
  now: number;
  previousDynamic: DynamicAssignment[];
  enlargedId?: string | null;
}): { ids: string[]; dynamic: DynamicAssignment[]; reasons: Record<string, string> } {
  const known = new Set(opts.cameraIds);
  const pins: string[] = [];
  for (const id of opts.pinnedIds) {
    if (!known.has(id) || pins.includes(id)) continue;
    pins.push(id);
    if (pins.length >= opts.slotCount) break;
  }
  const pinSet = new Set(pins);

  if (opts.enlargedId && known.has(opts.enlargedId)) {
    return { ids: [opts.enlargedId], dynamic: opts.previousDynamic, reasons: {} };
  }

  const slotsLeft = Math.max(0, opts.slotCount - pins.length);
  if (!opts.smart) {
    const rest = opts.cameraIds.filter((id) => !pinSet.has(id)).slice(0, slotsLeft);
    return { ids: [...pins, ...rest], dynamic: [], reasons: {} };
  }

  const best = bestRecentAlert(opts.alerts, opts.now);
  const ranked = [...best.values()].sort((a, b) => {
    const rankDelta = severityRank(a.severity) - severityRank(b.severity);
    if (rankDelta !== 0) return rankDelta;
    return instantMs(b.created_at) - instantMs(a.created_at);
  });
  const reasons: Record<string, string> = {};
  const used = new Set(pins);
  const nextDynamic: DynamicAssignment[] = [];

  const remember = (assignment: DynamicAssignment) => {
    if (nextDynamic.length >= slotsLeft || used.has(assignment.cameraId)) return;
    nextDynamic.push(assignment);
    used.add(assignment.cameraId);
    reasons[assignment.cameraId] = assignment.reason;
  };

  if (opts.paused) {
    for (const prev of opts.previousDynamic) {
      if (!known.has(prev.cameraId) || pinSet.has(prev.cameraId)) continue;
      const alert = best.get(prev.cameraId);
      remember(
        alert
          ? { ...prev, eventId: alert.id, reason: reasonFor(alert) }
          : prev,
      );
    }
  } else {
    const held = opts.previousDynamic.filter(
      (prev) =>
        known.has(prev.cameraId) &&
        !pinSet.has(prev.cameraId) &&
        opts.now - prev.since < opts.holdMs,
    );
    for (const prev of held) {
      const alert = best.get(prev.cameraId);
      remember(alert ? { ...prev, reason: reasonFor(alert) } : prev);
    }
    const critical = ranked.find(
      (alert) => severityRank(alert.severity) === 0 && !used.has(alert.camera_id),
    );
    if (critical) {
      const victimIndex = nextDynamic.findIndex(
        (slot) => severityRank(best.get(slot.cameraId)?.severity ?? "info") > 0,
      );
      if (victimIndex >= 0) {
        const victim = nextDynamic[victimIndex]!;
        used.delete(victim.cameraId);
        delete reasons[victim.cameraId];
        const replacement: DynamicAssignment = {
          cameraId: critical.camera_id,
          since: opts.now,
          eventId: critical.id,
          reason: reasonFor(critical),
        };
        nextDynamic[victimIndex] = replacement;
        used.add(replacement.cameraId);
        reasons[replacement.cameraId] = replacement.reason;
      }
    }
    for (const alert of ranked) {
      if (nextDynamic.length >= slotsLeft) break;
      if (used.has(alert.camera_id) || !known.has(alert.camera_id)) continue;
      remember({
        cameraId: alert.camera_id,
        since: opts.now,
        eventId: alert.id,
        reason: reasonFor(alert),
      });
    }
  }

  const filler: string[] = [];
  for (const id of opts.cameraIds) {
    if (nextDynamic.length + filler.length >= slotsLeft) break;
    if (used.has(id)) continue;
    filler.push(id);
    used.add(id);
  }

  return {
    ids: [...pins, ...nextDynamic.map((slot) => slot.cameraId), ...filler].slice(0, opts.slotCount),
    dynamic: nextDynamic,
    reasons,
  };
}

export const FRESH_FRAME_SEC = 4;

export type LiveCandidate = {
  id: string;
  enabled: boolean;
  connection: string | null;
  running: boolean;
  frameAgeSec: number | null;
};

/** Prefer a camera that currently has a fresh analyzed frame. Never treat catalog "online" alone as live video. */
export function pickLiveCamera(candidates: LiveCandidate[]): string | null {
  const fresh = candidates
    .filter(
      (camera) =>
        camera.enabled &&
        camera.running &&
        camera.connection === "online" &&
        camera.frameAgeSec != null &&
        camera.frameAgeSec >= 0 &&
        camera.frameAgeSec < FRESH_FRAME_SEC,
    )
    .sort((a, b) => (a.frameAgeSec ?? 99) - (b.frameAgeSec ?? 99));
  return fresh[0]?.id ?? null;
}

export function isFreshLive(
  status: { running?: boolean; connection_state?: string; frame_age_sec?: number | null } | null | undefined,
  hasFrame: boolean,
): boolean {
  if (!hasFrame || !status?.running || status.connection_state !== "online") return false;
  const age = status.frame_age_sec;
  return age != null && age >= 0 && age < FRESH_FRAME_SEC;
}

export function suggestedFeedWidth(mode: DisplayMode): number {
  switch (mode) {
    case "security":
      return 460;
    case "monitoring":
      return 300;
    case "analytics":
      return 320;
    default:
      return 380;
  }
}
