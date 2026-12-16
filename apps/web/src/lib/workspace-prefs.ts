/**
 * Local UI preferences for command-control workspaces.
 * Never stores evidence, tokens, or event payloads.
 */

export type VideoWallLayout = "1" | "2x2" | "3x3" | "4x4";

const LAYOUT_KEY = "vl.cc.wallLayout";
const RAIL_EXPANDED_KEY = "vl.cc.railExpanded";
const QUEUE_WIDTH_KEY = "vl.cc.queueWidth";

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
  if (Number.isFinite(n) && n >= 240 && n <= 480) return n;
  return fallback;
}

export function saveQueueWidth(width: number): void {
  safeSet(QUEUE_WIDTH_KEY, String(Math.round(width)));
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
