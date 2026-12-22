import { describe, expect, it } from "vitest";
import { formatEventTime, groupEventsByDate } from "@/lib/event-timeline";
import { rangeFor } from "@/lib/metrics";
import {
  formatClockTime,
  formatDateTime,
  fromZonedInput,
  parseInstant,
  toZonedInput,
} from "@/lib/time";
import type { EventItem } from "@/lib/types";

function ev(id: string, started_at: string): EventItem {
  return {
    id,
    camera_id: "c1",
    rule_id: "r1",
    type: "line_cross",
    severity: "warning",
    object_class: "car",
    track_id: null,
    zone_id: null,
    confidence: null,
    started_at,
    ended_at: null,
    state: "new",
    message_he: "חצייה",
    payload: {},
    created_at: started_at,
  };
}

describe("timestamp contract", () => {
  it("treats a naive API timestamp as UTC", () => {
    expect(parseInstant("2026-12-22T06:27:16.760180").toISOString()).toBe("2026-12-22T06:27:16.760Z");
  });

  it("displays the confirmed winter event at 08:27 in Asia/Jerusalem", () => {
    expect(formatClockTime("2026-12-22T06:27:16.760180Z")).toBe("08:27");
    expect(formatEventTime("2026-12-22T06:27:16.760180")).toBe("08:27");
    expect(formatDateTime("2026-12-22T06:27:16.760180Z")).toContain("08:27");
  });

  it("displays summer Israel time with DST, not a fixed offset", () => {
    expect(formatClockTime("2026-07-01T06:27:16Z")).toBe("09:27");
  });

  it("keeps the same instant when the browser timezone differs", () => {
    const previous = process.env.TZ;
    process.env.TZ = "America/New_York";
    try {
      expect(formatClockTime("2026-12-22T06:27:16.760180Z", { timeZone: "Asia/Jerusalem" })).toBe("08:27");
    } finally {
      process.env.TZ = previous;
    }
  });

  it("uses Jerusalem midnight across a winter day boundary", () => {
    const now = parseInstant("2026-12-21T22:30:00Z"); // 00:30 on Dec 22 in Jerusalem
    const { from, to } = rangeFor("today", now);
    expect(from).toBe("2026-12-21T22:00:00.000Z");
    expect(to).toBe("2026-12-22T22:00:00.000Z");
  });

  it("uses a 23-hour Jerusalem day when DST starts", () => {
    const now = parseInstant("2026-03-27T10:00:00Z");
    const { from, to } = rangeFor("today", now);
    expect(Date.parse(to) - Date.parse(from)).toBe(23 * 3600 * 1000);
  });

  it("round-trips a datetime-local filter in Asia/Jerusalem", () => {
    const iso = fromZonedInput("2026-12-22T08:27");
    expect(iso).toBe("2026-12-22T06:27:00.000Z");
    expect(toZonedInput(iso)).toBe("2026-12-22T08:27");
  });

  it("groups today and yesterday on the Jerusalem calendar", () => {
    const now = parseInstant("2026-10-08T09:00:00Z");
    const groups = groupEventsByDate(
      [
        ev("1", "2026-10-08T06:52:00Z"),
        ev("3", "2026-10-07T20:48:00Z"),
        ev("4", "2026-10-06T15:00:00Z"),
      ],
      now,
    );
    expect(groups[0]!.label).toBe("היום");
    expect(groups[1]!.label).toBe("אתמול");
    expect(groups[0]!.events.map((item) => item.id)).toEqual(["1"]);
  });
});
