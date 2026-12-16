import { describe, expect, it } from "vitest";
import {
  dispositionHe,
  eventMatchesFilters,
  mergeEventByRevision,
  upsertFilteredEvents,
} from "@/lib/event-workspace";
import type { EventItem } from "@/lib/types";

const sample = (id: string, patch: Partial<EventItem> = {}): EventItem => ({
  id,
  camera_id: "cam1",
  zone_id: "z1",
  rule_id: "r1",
  type: "zone_presence",
  object_class: "person",
  track_id: 1,
  confidence: 0.9,
  severity: "warning",
  state: "new",
  message_he: "אירוע בדיקה",
  started_at: "2026-01-01T12:00:00Z",
  ended_at: null,
  payload: {},
  created_at: "2026-01-01T12:00:00Z",
  revision: 1,
  ...patch,
});

describe("event workspace helpers", () => {
  it("maps dispositions to Hebrew", () => {
    expect(dispositionHe("confirmed_security_event")).toBe("אירוע אבטחה אמיתי");
    expect(dispositionHe("false_alarm")).toBe("התראת שווא");
  });

  it("filters operational events and excludes lab when requested", () => {
    const lab = sample("lab", { source_analysis_run_id: "run1" });
    const ops = sample("ops");
    expect(eventMatchesFilters(lab, { exclude_lab: true })).toBe(false);
    expect(eventMatchesFilters(ops, { exclude_lab: true, state: "new" })).toBe(true);
    expect(eventMatchesFilters(ops, { state: "resolved" })).toBe(false);
  });

  it("never lets older revisions overwrite newer ones", () => {
    const current = sample("e1", { revision: 3, state: "in_progress" });
    const stale = sample("e1", { revision: 2, state: "new" });
    expect(mergeEventByRevision(current, stale).state).toBe("in_progress");
  });

  it("upserts and removes events that no longer match filters", () => {
    const list = [sample("e1", { state: "new" })];
    const updated = sample("e1", { state: "resolved", revision: 2 });
    const next = upsertFilteredEvents(list, updated, { state: "new" });
    expect(next).toHaveLength(0);
  });
});
