/**
 * Local UI preferences for command-control workspaces.
 * Never stores evidence, tokens, or event payloads.
 */

export type VideoWallLayout = "1" | "2x2" | "3x3" | "4x4";

export type DisplayMode = "balanced" | "security" | "monitoring" | "analytics";
export type AlertWindowId = "15m" | "1h" | "24h";

const LAYOUT_KEY = "vl.cc.wallLayout";
const RAIL_EXPANDED_KEY = "vl.cc.railExpanded";
const QUEUE_WIDTH_KEY = "vl.cc.queueWidth";
const MODE_KEY = "vl.cc.displayMode";
const WINDOW_KEY = "vl.cc.alertWindow";
const SMART_KEY = "vl.cc.smartView";
const HOLD_KEY = "vl.cc.smartHoldSec";
const PINS_KEY = "vl.cc.pinnedCameras";
const OVERLAY_KEY = "vl.cc.spatialOverlays";
const WIDGETS_KEY = "vl.cc.analyticsWidgets";

export type AnalyticsWidgetPref = {
  id: string;
  cameraId: string;
  size: "compact" | "expanded";
  windowId: AlertWindowId;
};

function safeGet(key: string): string | null {
  try {
    if (typeof window === "undefined") return null;
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function safeSet(key: string, value: string): void {
  try {
    if (typeof window === "undefined") return;
    window.localStorage.setItem(key, value);
  } catch {
    /* ignore quota / private mode */
  }
}

export function hasSavedWallLayout(): boolean {
  return safeGet(LAYOUT_KEY) != null;
}

export function loadWallLayout(fallback: VideoWallLayout = "2x2"): VideoWallLayout {
  const raw = safeGet(LAYOUT_KEY);
  if (raw === "1" || raw === "2x2" || raw === "3x3" || raw === "4x4") return raw;
  return fallback;
}

export function saveWallLayout(layout: VideoWallLayout): void {
  safeSet(LAYOUT_KEY, layout);
}

export function loadRailExpanded(fallback = false): boolean {
  const raw = safeGet(RAIL_EXPANDED_KEY);
  if (raw === "1") return true;
  if (raw === "0") return false;
  return fallback;
}

export function saveRailExpanded(expanded: boolean): void {
  safeSet(RAIL_EXPANDED_KEY, expanded ? "1" : "0");
}

export function loadQueueWidth(fallback = 320): number {
  const raw = safeGet(QUEUE_WIDTH_KEY);
  const n = raw ? Number(raw) : NaN;
  if (Number.isFinite(n) && n >= 260 && n <= 640) return n;
  return fallback;
}

export function saveQueueWidth(width: number): void {
  safeSet(QUEUE_WIDTH_KEY, String(Math.round(width)));
}

export function loadDisplayMode(fallback: DisplayMode = "balanced"): DisplayMode {
  const raw = safeGet(MODE_KEY);
  if (raw === "balanced" || raw === "security" || raw === "monitoring" || raw === "analytics") return raw;
  return fallback;
}

export function saveDisplayMode(mode: DisplayMode): void {
  safeSet(MODE_KEY, mode);
}

export function loadAlertWindow(fallback: AlertWindowId = "15m"): AlertWindowId {
  const raw = safeGet(WINDOW_KEY);
  if (raw === "15m" || raw === "1h" || raw === "24h") return raw;
  return fallback;
}

export function saveAlertWindow(id: AlertWindowId): void {
  safeSet(WINDOW_KEY, id);
}

export function loadSmartView(fallback = false): boolean {
  const raw = safeGet(SMART_KEY);
  if (raw === "1") return true;
  if (raw === "0") return false;
  return fallback;
}

export function saveSmartView(on: boolean): void {
  safeSet(SMART_KEY, on ? "1" : "0");
}

export function loadSmartHoldSec(fallback = 30): number {
  const n = Number(safeGet(HOLD_KEY));
  if (n === 15 || n === 30 || n === 60) return n;
  return fallback;
}

export function saveSmartHoldSec(seconds: number): void {
  safeSet(HOLD_KEY, String(seconds));
}

export function loadPinnedCameras(): string[] {
  const raw = safeGet(PINS_KEY);
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((id): id is string => typeof id === "string" && id.length > 0 && id.length < 80);
  } catch {
    return [];
  }
}

export function savePinnedCameras(ids: string[]): void {
  safeSet(PINS_KEY, JSON.stringify(ids.slice(0, 16)));
}

export function loadSpatialOverlays(fallback = true): boolean {
  const raw = safeGet(OVERLAY_KEY);
  if (raw === "1") return true;
  if (raw === "0") return false;
  return fallback;
}

export function saveSpatialOverlays(on: boolean): void {
  safeSet(OVERLAY_KEY, on ? "1" : "0");
}

export function loadAnalyticsWidgets(): AnalyticsWidgetPref[] {
  const raw = safeGet(WIDGETS_KEY);
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) return [];
    return parsed.flatMap((item) => {
      if (!item || typeof item !== "object") return [];
      const row = item as Partial<AnalyticsWidgetPref>;
      if (typeof row.id !== "string" || typeof row.cameraId !== "string") return [];
      const windowId: AlertWindowId = row.windowId === "1h" || row.windowId === "24h" ? row.windowId : "15m";
      return [
        {
          id: row.id,
          cameraId: row.cameraId,
          size: row.size === "expanded" ? "expanded" : "compact",
          windowId,
        } satisfies AnalyticsWidgetPref,
      ];
    });
  } catch {
    return [];
  }
}

export function saveAnalyticsWidgets(widgets: AnalyticsWidgetPref[]): void {
  safeSet(WIDGETS_KEY, JSON.stringify(widgets.slice(0, 12)));
}

const CANVAS_KEY = "vl.cc.canvasMetrics";

/** null = show the camera's enabled metrics (up to five). An array is an explicit selection. */
export function loadCanvasMetrics(cameraId: string): string[] | null {
  const raw = safeGet(CANVAS_KEY);
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as Record<string, unknown>;
    const value = parsed[cameraId];
    if (!Array.isArray(value)) return null;
    return value.filter((item): item is string => typeof item === "string").slice(0, 5);
  } catch {
    return null;
  }
}

export function saveCanvasMetrics(cameraId: string, ids: string[]): void {
  let current: Record<string, string[]> = {};
  const raw = safeGet(CANVAS_KEY);
  if (raw) {
    try {
      const parsed = JSON.parse(raw) as Record<string, string[]>;
      if (parsed && typeof parsed === "object") current = parsed;
    } catch {
      current = {};
    }
  }
  current[cameraId] = ids.slice(0, 5);
  safeSet(CANVAS_KEY, JSON.stringify(current));
}

export function layoutCellCount(layout: VideoWallLayout): number {
  switch (layout) {
    case "1":
      return 1;
    case "2x2":
      return 4;
    case "3x3":
      return 9;
    case "4x4":
      return 16;
  }
}

export function layoutGridClass(layout: VideoWallLayout): string {
  switch (layout) {
    case "1":
      return "grid-cols-1 grid-rows-1";
    case "2x2":
      return "grid-cols-2 grid-rows-2";
    case "3x3":
      return "grid-cols-3 grid-rows-3";
    case "4x4":
      return "grid-cols-4 grid-rows-4";
  }
}
