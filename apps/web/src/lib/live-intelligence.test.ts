import { describe, expect, it } from "vitest";
import {
  alertWindowStartIso,
  isFreshLive,
  mergeAlerts,
  pickLiveCamera,
  selectWallCameras,
  wallPresentation,
  type AlertRef,
} from "@/lib/live-intelligence";
import type { EventItem } from "@/lib/types";

function alert(partial: Partial<AlertRef> & Pick<AlertRef, "id" | "camera_id">): AlertRef {
  return {
    severity: "warning",
    created_at: new Date().toISOString(),
    title: "חדירה לאזור",
    ...partial,
  };
}

function event(partial: Partial<EventItem> & Pick<EventItem, "id">): EventItem {
  return {
    camera_id: "c1",
    rule_id: null,
    type: "zone_enter",
    severity: "warning",
    object_class: "person",
    track_id: null,
    zone_id: null,
    confidence: null,
    started_at: "2026-12-17T05:00:00.000Z",
    ended_at: null,
    state: "new",
    message_he: null,
    payload: {},
    created_at: "2026-12-17T05:00:00.000Z",
    ...partial,
  };
}

describe("live intelligence helpers", () => {
  it("builds a window start in the past", () => {
    const now = Date.parse("2026-12-17T08:00:00.000Z");
    expect(alertWindowStartIso("15m", now)).toBe("2026-12-17T07:45:00.000Z");
  });

  it("does not pad one or two cameras with empty tiles", () => {
    expect(wallPresentation(1, "4x4").slots).toBe(1);
    expect(wallPresentation(1, "4x4").fillEmpty).toBe(false);
    expect(wallPresentation(2, "3x3").className).toContain("grid-cols-2");
    expect(wallPresentation(2, "3x3").slots).toBe(2);
    expect(wallPresentation(5, "2x2").slots).toBe(4);
    expect(wallPresentation(3, "3x3").fillEmpty).toBe(true);
  });

  it("merges alerts newest-first without duplicates or lab rows", () => {
    const merged = mergeAlerts(
      [event({ id: "a", created_at: "2026-12-17T05:00:00.000Z", revision: 1 })],
      [
        event({ id: "a", created_at: "2026-12-17T05:00:00.000Z", revision: 2, message_he: "עודכן" }),
        event({ id: "b", created_at: "2026-12-17T06:00:00.000Z" }),
        event({ id: "lab", created_at: "2026-12-17T07:00:00.000Z", source_analysis_run_id: "run" }),
      ],
    );
    expect(merged.map((item) => item.id)).toEqual(["b", "a"]);
    expect(merged[1]?.message_he).toBe("עודכן");
  });

  it("keeps pinned cameras and fills the rest in stable order when smart view is off", () => {
    const result = selectWallCameras({
      cameraIds: ["a", "b", "c"],
      pinnedIds: ["c"],
      alerts: [],
      slotCount: 2,
      smart: false,
      paused: false,
      holdMs: 30_000,
      now: 1_000,
      previousDynamic: [],
    });
    expect(result.ids).toEqual(["c", "a"]);
    expect(result.dynamic).toEqual([]);
  });

  it("prioritizes a recent critical alert and explains the selection", () => {
    const now = Date.parse("2026-12-17T08:00:00.000Z");
    const result = selectWallCameras({
      cameraIds: ["gate", "yard"],
      pinnedIds: [],
      alerts: [
        alert({
          id: "e1",
          camera_id: "yard",
          severity: "critical",
          created_at: "2026-12-17T07:58:00.000Z",
          title: "חדירה לאזור מוגבל",
        }),
        alert({
          id: "e2",
          camera_id: "gate",
          severity: "info",
          created_at: "2026-12-17T07:59:00.000Z",
          title: "חצייה",
        }),
      ],
      slotCount: 1,
      smart: true,
      paused: false,
      holdMs: 30_000,
      now,
      previousDynamic: [],
    });
    expect(result.ids).toEqual(["yard"]);
    expect(result.reasons.yard).toBe("התראה אחרונה: חדירה לאזור מוגבל");
  });

  it("holds a camera so a newer same-rank alert does not immediately replace it", () => {
    const now = Date.parse("2026-12-17T08:00:00.000Z");
    const result = selectWallCameras({
      cameraIds: ["a", "b"],
      pinnedIds: [],
      alerts: [
        alert({ id: "old", camera_id: "a", severity: "warning", created_at: "2026-12-17T07:50:00.000Z", title: "א" }),
        alert({ id: "new", camera_id: "b", severity: "warning", created_at: "2026-12-17T07:59:00.000Z", title: "ב" }),
      ],
      slotCount: 1,
      smart: true,
      paused: false,
      holdMs: 30_000,
      now,
      previousDynamic: [
        { cameraId: "a", since: now - 5_000, eventId: "old", reason: "התראה אחרונה: א" },
      ],
    });
    expect(result.ids[0]).toBe("a");
  });

  it("lets a new critical alert replace a held non-critical camera", () => {
    const now = Date.parse("2026-12-17T08:00:00.000Z");
    const result = selectWallCameras({
      cameraIds: ["a", "b"],
      pinnedIds: [],
      alerts: [
        alert({ id: "held", camera_id: "a", severity: "warning", created_at: "2026-12-17T07:59:00.000Z", title: "אזהרה" }),
        alert({ id: "crit", camera_id: "b", severity: "critical", created_at: "2026-12-17T07:59:30.000Z", title: "קריטי" }),
      ],
      slotCount: 1,
      smart: true,
      paused: false,
      holdMs: 30_000,
      now,
      previousDynamic: [
        { cameraId: "a", since: now - 5_000, eventId: "held", reason: "התראה אחרונה: אזהרה" },
      ],
    });
    expect(result.ids).toEqual(["b"]);
  });

  it("does not switch cameras while smart view is paused or a camera is enlarged", () => {
    const now = Date.parse("2026-12-17T08:00:00.000Z");
    const paused = selectWallCameras({
      cameraIds: ["a", "b"],
      pinnedIds: [],
      alerts: [alert({ id: "e", camera_id: "b", severity: "critical", created_at: "2026-12-17T07:59:00.000Z", title: "קריטי" })],
      slotCount: 1,
      smart: true,
      paused: true,
      holdMs: 1,
      now,
      previousDynamic: [{ cameraId: "a", since: now - 120_000, eventId: "old", reason: "התראה אחרונה: ישנה" }],
    });
    expect(paused.ids).toEqual(["a"]);

    const enlarged = selectWallCameras({
      cameraIds: ["a", "b"],
      pinnedIds: ["b"],
      alerts: [],
      slotCount: 2,
      smart: true,
      paused: false,
      holdMs: 30_000,
      now,
      previousDynamic: [],
      enlargedId: "a",
    });
    expect(enlarged.ids).toEqual(["a"]);
  });

  it("picks the camera with a fresh frame instead of a catalog-online camera without video", () => {
    expect(
      pickLiveCamera([
        { id: "stale", enabled: true, connection: "online", running: false, frameAgeSec: null },
        { id: "jackson", enabled: true, connection: "online", running: true, frameAgeSec: 0.2 },
        { id: "off", enabled: false, connection: "disabled", running: false, frameAgeSec: null },
      ]),
    ).toBe("jackson");
    expect(pickLiveCamera([{ id: "black", enabled: true, connection: "online", running: true, frameAgeSec: 30 }])).toBeNull();
    expect(isFreshLive({ running: true, connection_state: "online", frame_age_sec: 0.4 }, true)).toBe(true);
    expect(isFreshLive({ running: true, connection_state: "online", frame_age_sec: 0.4 }, false)).toBe(false);
  });

  it("stays usable when there are no recent alerts", () => {
    const result = selectWallCameras({
      cameraIds: ["gate"],
      pinnedIds: [],
      alerts: [],
      slotCount: 1,
      smart: true,
      paused: false,
      holdMs: 30_000,
      now: Date.now(),
      previousDynamic: [],
    });
    expect(result.ids).toEqual(["gate"]);
    expect(result.reasons).toEqual({});
  });
});
