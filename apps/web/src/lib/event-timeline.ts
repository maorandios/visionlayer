/**
 * Events timeline helpers — date grouping, icons, display copy.
 * Events are chronological history (no workflow states).
 */
import type { LucideIcon } from "lucide-react";
import {
  ArrowLeftRight,
  Bell,
  Clock,
  Eye,
  LogIn,
  LogOut,
  Users,
} from "lucide-react";
import type { EventItem } from "@/lib/types";
import {
  addZonedDays,
  formatClockTime,
  instantMs,
  parseInstant,
  startOfZonedDay,
  DISPLAY_TIME_ZONE,
  zonedDayKey,
} from "@/lib/time";

export type EventDateGroup = {
  key: string;
  label: string;
  events: EventItem[];
};

/** Sort newest first, then group by the configured display calendar day. */
export function groupEventsByDate(
  events: EventItem[],
  now: Date = new Date(),
): EventDateGroup[] {
  const sorted = [...events].sort((a, b) => instantMs(b.started_at) - instantMs(a.started_at));

  const today = startOfZonedDay(now);
  const yesterday = addZonedDays(today, -1);
  const todayKey = zonedDayKey(today);
  const yesterdayKey = zonedDayKey(yesterday);

  const map = new Map<string, EventItem[]>();
  for (const ev of sorted) {
    const key = zonedDayKey(parseInstant(ev.started_at));
    const list = map.get(key);
    if (list) list.push(ev);
    else map.set(key, [ev]);
  }

  const groups: EventDateGroup[] = [];
  for (const [key, items] of map) {
    let label: string;
    if (key === todayKey) label = "היום";
    else if (key === yesterdayKey) label = "אתמול";
    else {
      const d = parseInstant(items[0]!.started_at);
      label = new Intl.DateTimeFormat("he-IL", {
        day: "numeric",
        month: "long",
        timeZone: DISPLAY_TIME_ZONE,
      })
        .formatToParts(d)
        .filter((p) => p.type === "day" || p.type === "month" || p.type === "literal")
        .map((p) => p.value)
        .join("")
        .replace(/\s+/g, " ")
        .trim();
    }
    groups.push({ key, label, events: items });
  }
  return groups;
}

/** Clock time only — date is in the section heading. */
export function formatEventTime(iso: string): string {
  return formatClockTime(iso);
}

export function eventTitle(event: EventItem, fallbackObject: string): string {
  return event.message_he?.trim() || fallbackObject;
}

/** Lucide icon for event/rule behavior (not workflow state). */
export function eventTypeIcon(type: string): LucideIcon {
  switch (type) {
    case "zone_enter":
      return LogIn;
    case "zone_exit":
      return LogOut;
    case "line_cross":
      return ArrowLeftRight;
    case "dwell":
      return Clock;
    case "count_threshold":
    case "count_progress":
      return Users;
    case "zone_presence":
    case "presence":
    case "rule_match":
      return Eye;
    default:
      return Bell;
  }
}

export function payloadString(payload: Record<string, unknown>, key: string): string | null {
  const v = payload[key];
  return typeof v === "string" && v.trim() ? v.trim() : null;
}

export function payloadNumber(payload: Record<string, unknown>, key: string): number | null {
  const v = payload[key];
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

export function formatDurationHe(seconds: number): string {
  const s = Math.max(0, Math.round(seconds));
  const m = Math.floor(s / 60);
  const r = s % 60;
  if (m <= 0) return `${r} שניות`;
  return `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")} דקות`;
}

/** Neutral fallback — never imply כניסה/יציאה from a_to_b alone (line labels own that meaning). */
export function directionLabelHe(dir: string | null | undefined): string | null {
  if (!dir || dir === "any") return null;
  if (dir === "a_to_b" || dir === "b_to_a") return "לפי כיוון החצייה";
  return null;
}
