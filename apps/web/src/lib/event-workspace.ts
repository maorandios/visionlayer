/**
 * Security Operations Event Workspace helpers (Phase 3.3.5D.2).
 */
import type {
  EventItem,
  EventListParams,
  EventResolutionDisposition,
} from "@/lib/types";
import { instantMs } from "@/lib/time";

export const DISPOSITIONS: Array<{
  value: EventResolutionDisposition;
  labelHe: string;
}> = [
  { value: "confirmed_security_event", labelHe: "אירוע אבטחה אמיתי" },
  { value: "false_alarm", labelHe: "התראת שווא" },
  { value: "authorized_activity", labelHe: "פעילות תקינה ומורשית" },
  { value: "inconclusive", labelHe: "לא ניתן לקבוע" },
];

export function dispositionHe(value: string | null | undefined): string {
  if (!value) return "—";
  return DISPOSITIONS.find((d) => d.value === value)?.labelHe ?? value;
}

export function severityTone(
  severity: string | null | undefined,
): "neutral" | "warning" | "danger" | "accent" {
  if (severity === "critical") return "danger";
  if (severity === "warning") return "warning";
  if (severity === "info") return "accent";
  return "neutral";
}

export function stateTone(
  state: string | null | undefined,
): "neutral" | "warning" | "danger" | "accent" | "success" | "dashed" {
  if (state === "new") return "accent";
  if (state === "in_progress") return "warning";
  if (state === "resolved") return "success";
  if (state === "acknowledged") return "dashed";
  return "neutral";
}

export function canAssignRole(role: string | null | undefined): boolean {
  return role === "admin" || role === "supervisor";
}

export function canReopenRole(role: string | null | undefined): boolean {
  return role === "admin" || role === "supervisor";
}

export function eventMatchesFilters(event: EventItem, filters: EventListParams): boolean {
  if (filters.camera_id && event.camera_id !== filters.camera_id) return false;
  if (filters.state) {
    if (event.state !== filters.state) return false;
  }
  if (filters.severity && event.severity !== filters.severity) return false;
  if (filters.type && event.type !== filters.type) return false;
  if (filters.object_class && event.object_class !== filters.object_class) return false;
  if (filters.assigned_user_id && event.assigned_user_id !== filters.assigned_user_id) {
    return false;
  }
  if (filters.disposition && event.resolution_disposition !== filters.disposition) {
    return false;
  }
  if (filters.exclude_lab && event.source_analysis_run_id) return false;
  if (filters.scenario_id) {
    const ctx = event.context ?? {};
    const payload = event.payload ?? {};
    const sid =
      (typeof ctx.scenario_id === "string" ? ctx.scenario_id : null) ??
      (typeof payload.scenario_id === "string" ? payload.scenario_id : null);
    if (sid !== filters.scenario_id) return false;
  }
  if (filters.object_family) {
    const ctx = event.context ?? {};
    const fam = typeof ctx.object_family === "string" ? ctx.object_family : null;
    if (fam !== filters.object_family) return false;
  }
  if (filters.created_from) {
    if (instantMs(event.created_at) < instantMs(filters.created_from)) {
      return false;
    }
  }
  if (filters.created_to) {
    if (instantMs(event.created_at) > instantMs(filters.created_to)) {
      return false;
    }
  }
  return true;
}

export function mergeEventByRevision(current: EventItem | null, incoming: EventItem): EventItem {
  if (!current) return incoming;
  const curRev = typeof current.revision === "number" ? current.revision : 1;
  const nextRev = typeof incoming.revision === "number" ? incoming.revision : 1;
  if (nextRev < curRev) return current;
  return { ...current, ...incoming };
}

export function upsertFilteredEvents(
  events: EventItem[],
  incoming: EventItem,
  filters: EventListParams,
): EventItem[] {
  const matches = eventMatchesFilters(incoming, filters);
  const idx = events.findIndex((e) => e.id === incoming.id);
  if (idx < 0) {
    if (!matches) return events;
    return [incoming, ...events];
  }
  const merged = mergeEventByRevision(events[idx]!, incoming);
  if (!eventMatchesFilters(merged, filters)) {
    return events.filter((e) => e.id !== incoming.id);
  }
  const next = [...events];
  next[idx] = merged;
  return next;
}

export function activityActionHe(action: string): string {
  switch (action) {
    case "created":
      return "יצירת אירוע";
    case "claimed":
    case "claim":
      return "קבלת טיפול";
    case "assigned":
    case "assign":
    case "reassigned":
      return "שיוך מפעיל";
    case "note":
    case "note_added":
      return "הערת מפעיל";
    case "resolved":
    case "resolve":
      return "סגירת אירוע";
    case "reopened":
    case "reopen":
      return "פתיחה מחדש";
    case "acknowledged":
      return "אישור ישן (תאימות)";
    default:
      return action;
  }
}

export function contextString(
  event: EventItem,
  key: string,
): string | null {
  const ctx = event.context ?? {};
  const payload = event.payload ?? {};
  const fromCtx = ctx[key];
  if (typeof fromCtx === "string" && fromCtx.trim()) return fromCtx;
  const fromPayload = payload[key];
  if (typeof fromPayload === "string" && fromPayload.trim()) return fromPayload;
  return null;
}

export function filtersHaveActiveConstraints(filters: EventListParams): boolean {
  return Boolean(
    filters.camera_id ||
      filters.state ||
      filters.severity ||
      filters.scenario_id ||
      filters.type ||
      filters.object_class ||
      filters.object_family ||
      filters.assigned_user_id ||
      filters.disposition ||
      filters.created_from ||
      filters.created_to,
  );
}
