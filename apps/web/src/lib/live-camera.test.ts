import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { cameraCapabilities } from "@/lib/camera-capabilities";
import { inferCameraSource, sourceTypeLabelHe } from "@/lib/camera-source";
import { resolveCameraUiStatus } from "@/lib/camera-status";
import {
  formatFps,
  formatFrameAge,
  LIVE_FRAME_POLL_MS,
  liveStateLabelKey,
  liveStateToCameraStatus,
} from "@/lib/live-camera";
import { t } from "@/i18n/he";

const src = (p: string) => readFileSync(join(__dirname, "..", p), "utf8");

describe("live RTSP camera helpers", () => {
  it("maps every connection state to a Hebrew label", () => {
    for (const s of ["online", "connecting", "reconnecting", "offline", "error", "disabled"] as const) {
      expect(t(liveStateLabelKey(s)).length).toBeGreaterThan(0);
    }
    expect(t(liveStateLabelKey("online"))).toBe("מחוברת");
    expect(t(liveStateLabelKey("reconnecting"))).toBe("מתחברת מחדש...");
  });

  it("maps live state onto the existing camera status vocabulary", () => {
    expect(liveStateToCameraStatus("online")).toBe("online");
    expect(liveStateToCameraStatus("connecting")).toBe("connecting");
    expect(liveStateToCameraStatus("reconnecting")).toBe("connecting");
    expect(liveStateToCameraStatus("offline")).toBe("offline");
    expect(liveStateToCameraStatus("error")).toBe("source_error");
    expect(resolveCameraUiStatus({ enabled: true, status: liveStateToCameraStatus("reconnecting") })).toBe("connecting");
    expect(resolveCameraUiStatus({ enabled: false, status: "online" })).toBe("disabled");
  });

  it("formats measured values without inventing numbers", () => {
    expect(formatFps(24.75)).toBe("24.8");
    expect(formatFps(undefined)).toBe("—");
    expect(formatFrameAge(0.04)).toBe("40ms");
    expect(formatFrameAge(2.34)).toBe("2.3s");
    expect(formatFrameAge(null)).toBe("—");
  });

  it("recognises RTSP cameras by source_type and never treats them as test videos", () => {
    const cam = { id: "cam_abc", status: "online", source_type: "rtsp" };
    expect(inferCameraSource(cam).type).toBe("rtsp");
    const caps = cameraCapabilities(cam);
    expect(caps.isLive).toBe(true);
    expect(caps.supportsManualAnalysis).toBe(false);
    expect(caps.isTestSource).toBe(false);
    expect(sourceTypeLabelHe("rtsp")).toBe("מצלמת רשת");
    expect(cameraCapabilities({ id: "vcam_x", status: "online" }).isLive).toBe(false);
  });

  it("preview polling is bounded (<= ~10 requests/s)", () => {
    expect(LIVE_FRAME_POLL_MS).toBeGreaterThanOrEqual(100);
  });

  it("hook fetches frames with auth header only, one at a time, and cleans up", () => {
    const hook = src("lib/use-live-camera.ts");
    expect(hook).toContain("liveFrameBlob");
    expect(hook).toContain("URL.revokeObjectURL");
    expect(hook).toContain("ctrl.abort()");
    expect(hook).toContain("document.hidden"); // pauses in background tabs
    const api = src("lib/api.ts");
    expect(api).toContain("Authorization: `Bearer ${token}`");
    expect(api).not.toMatch(/live\/frame\.jpg\?[^`]*token=/); // no token in the URL
  });

  it("camera stage shows live frames + stats only for live cameras", () => {
    const stage = src("components/operations/CameraStage.tsx");
    expect(stage).toContain("useLiveCamera");
    expect(stage).toContain("LiveCameraBar");
    expect(stage).toContain("isLive");
    const bar = src("components/operations/LiveCameraBar.tsx");
    for (const id of ["live-received-fps", "live-detection-fps", "live-frame-age", "live-state", "live-toggle-analysis"]) {
      expect(bar).toContain(id);
    }
    expect(bar).toContain('dir="rtl"');
  });
});
