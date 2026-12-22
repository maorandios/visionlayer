import { describe, expect, it } from "vitest";
import { evidencePlayable, evidenceStatusMessage } from "@/lib/evidence-status";
import type { EventEvidence, EventItem } from "@/lib/types";

const event = (patch: Partial<EventItem> = {}): EventItem => ({
  id: "evt",
  camera_id: "cam_live_seattle_jackson",
  rule_id: "r1",
  type: "line_cross",
  severity: "critical",
  object_class: "car",
  track_id: 1,
  zone_id: null,
  confidence: 0.8,
  started_at: "2026-12-22T06:27:16.760180Z",
  ended_at: null,
  state: "new",
  message_he: "חצייה",
  payload: {},
  created_at: "2026-12-22T06:27:16Z",
  has_snapshot: true,
  has_clip: false,
  ...patch,
});

const evidence = (patch: Partial<EventEvidence>): EventEvidence => ({
  event_id: "evt",
  camera_id: "cam_live_seattle_jackson",
  status: "unavailable",
  clip_available: false,
  ...patch,
});

describe("evidence availability messages", () => {
  it("does not call unauthorized Seattle recording a failure", () => {
    const message = evidenceStatusMessage(
      evidence({ failure_reason: "no_rolling_buffer", reason_code: "recording_not_authorized" }),
      event(),
    );
    expect(message).toBe("מקור הווידאו אינו מורשה להקלטה");
    expect(evidencePlayable(evidence({ status: "unavailable" }), event())).toBe(false);
  });

  it("maps the required availability states", () => {
    const cam = event({ camera_id: "cam_lab" });
    expect(evidenceStatusMessage(evidence({ camera_id: "cam_lab", reason_code: "recording_disabled" }), cam)).toBe(
      "הקלטת וידאו אינה מופעלת במצלמה זו",
    );
    expect(evidenceStatusMessage(evidence({ camera_id: "cam_lab", reason_code: "buffer_warming" }), cam)).toBe(
      "מאגר הווידאו עדיין בהכנה",
    );
    expect(evidenceStatusMessage(evidence({ status: "processing" }), cam)).toBe("קליפ האירוע בהכנה");
    expect(evidenceStatusMessage(evidence({ status: "partial", clip_available: true }), event({ has_clip: true, camera_id: "cam_lab" }))).toBe(
      "קליפ חלקי — חלק מהווידאו אינו זמין",
    );
    expect(evidenceStatusMessage(evidence({ status: "failed" }), cam)).toBe("יצירת קליפ האירוע נכשלה");
    expect(evidenceStatusMessage(evidence({ status: "expired" }), cam)).toBe("הקליפ אינו זמין בהתאם למדיניות השמירה");
    expect(
      evidenceStatusMessage(evidence({ camera_id: "cam_lab", legacy: true, reason_code: "historical_no_video" }), cam),
    ).toBe("לא נשמר וידאו עבור אירוע זה");
  });

  it("offers playback only when a clip is playable", () => {
    expect(evidencePlayable(evidence({ status: "ready", clip_available: true }), event({ has_clip: true }))).toBe(true);
    expect(evidencePlayable(evidence({ status: "partial", clip_available: true }), event({ has_clip: true }))).toBe(true);
    expect(evidencePlayable(evidence({ status: "failed" }), event())).toBe(false);
  });
});
