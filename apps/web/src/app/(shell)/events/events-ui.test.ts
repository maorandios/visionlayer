import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

const root = (...parts: string[]) => resolve(__dirname, ...parts);

describe("security event workspace UI (Phase 3.3.5D.2)", () => {
  it("global /events page mounts EventWorkspace", () => {
    const page = readFileSync(root("page.tsx"), "utf8");
    expect(page).toContain("EventWorkspace");
    expect(page).toContain('mode="global"');
    expect(page).toContain("returnTo");
    expect(page).toContain("/dev/video-lab");
  });

  it("event detail supports claim/notes/resolve/reopen without auto-claim on view", () => {
    const detail = readFileSync(root("../../../components/events/EventDetailView.tsx"), "utf8");
    expect(detail).toContain("snapshotBlob");
    expect(detail).toContain("clipBlob");
    expect(detail).toContain("event-clip-player");
    expect(detail).toContain("eventMediaUnavailable");
    expect(detail).toContain("event-claim");
    expect(detail).toContain("claimEvent");
    expect(detail).toContain("EventResolveDialog");
    expect(detail).toContain("EventActivityHistory");
    expect(detail).toContain("event-workflow");
    expect(detail).toContain("liveRecordingUnavailable");
    expect(detail).toContain("Viewing does not claim");
    expect(detail).not.toContain('t("acknowledge")');
    const resolveDialog = readFileSync(
      root("../../../components/events/EventResolveDialog.tsx"),
      "utf8",
    );
    expect(resolveDialog).toContain("event-resolve-dialog");
    expect(resolveDialog).toContain("disposition-");
    expect(resolveDialog).toContain("DISPOSITIONS");
  });

  it("workspace queue shows severity, state, thumbnail and counters", () => {
    const workspace = readFileSync(root("../../../components/events/EventWorkspace.tsx"), "utf8");
    const queue = readFileSync(root("../../../components/events/EventQueue.tsx"), "utf8");
    const counters = readFileSync(root("../../../components/events/EventCounters.tsx"), "utf8");
    const filters = readFileSync(root("../../../components/events/EventFilters.tsx"), "utf8");
    expect(workspace).toContain("EventQueue");
    expect(workspace).toContain("EventCounters");
    expect(workspace).toContain("EventFilters");
    expect(workspace).toContain("listPage");
    expect(workspace).toContain("events.counts");
    expect(workspace).toContain("exclude_lab");
    expect(workspace).toContain("subscribeRealtime");
    expect(queue).toContain("EventThumbnail");
    expect(queue).toContain("severityHe");
    expect(queue).toContain("stateHe");
    expect(counters).toContain("counter-new");
    expect(counters).toContain("counter-in-progress");
    expect(counters).toContain("counter-resolved");
    expect(filters).toContain("filter-state");
    expect(filters).toContain("filter-severity");
    expect(filters).toContain("filter-disposition");
    expect(filters).toContain("filter-from");
  });

  it("camera operations panel reuses EventWorkspace camera-queue mode", () => {
    const panel = readFileSync(root("../../../components/operations/CameraOpsPanel.tsx"), "utf8");
    expect(panel).toContain("EventWorkspace");
    expect(panel).toContain('mode="camera-queue"');
    expect(panel).toContain("camera-tab-events");
    expect(panel).toContain("cameraId={camera.id}");
    expect(panel).toContain("EventDetailView");
    expect(panel).toContain("ops-panel-back");
    expect(panel).toContain("backToEvents");
  });

  it("severity and state Hebrew mappings match product labels", () => {
    const format = readFileSync(root("../../../lib/format.ts"), "utf8");
    expect(format).toContain('info: "נמוכה"');
    expect(format).toContain('warning: "בינונית"');
    expect(format).toContain('critical: "קריטית"');
    expect(format).toContain('new: "חדש"');
    expect(format).toContain('in_progress: "בטיפול"');
    expect(format).toContain('resolved: "סגור"');
    expect(format).toContain('acknowledged: "אושר (מסמך ישן)"');
  });

  it("api client exposes lifecycle endpoints and cursor list envelope", () => {
    const api = readFileSync(root("../../../lib/api.ts"), "utf8");
    expect(api).toContain("listPage");
    expect(api).toContain("counts");
    expect(api).toContain("reconcile");
    expect(api).toContain("claim");
    expect(api).toContain("resolve");
    expect(api).toContain("reopen");
    expect(api).toContain("activity");
    expect(api).toContain("/api/v1/auth/users");
  });
});
