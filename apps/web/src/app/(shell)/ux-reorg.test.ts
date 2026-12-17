import { readFileSync, existsSync } from "node:fs";
import { join, resolve } from "node:path";
import { describe, expect, it } from "vitest";

const read = (rel: string) => readFileSync(resolve(__dirname, rel), "utf8");
const root = join(__dirname, "..", "..", "..");

describe("command-control UX (Phase 3.3.5D.2B)", () => {
  it("home is Control & Monitoring; single-camera deep link keeps OperationsWorkspace", () => {
    const src = read("page.tsx");
    expect(src).toContain("ControlMonitoringWorkspace");
    expect(src).toContain("OperationsWorkspace");
    expect(src).toContain('search.get("camera")');
    expect(src).not.toContain("home-today");
    expect(src).not.toContain("dashboardTitle");
  });

  it("shell uses StatusBar + right NavRail + mobile bottom nav", () => {
    const shell = read("../../components/layout/AppShell.tsx");
    expect(shell).toContain("StatusBar");
    expect(shell).toContain("NavRail");
    expect(shell).toContain("DrawerMenu");
    expect(shell).toContain("BottomNav");
    expect(shell).toContain("ops-shell");
    expect(shell).toContain("h-dvh");
    expect(shell).toContain("overflow-hidden");
    expect(shell).not.toContain("Sidebar");
    const status = read("../../components/layout/StatusBar.tsx");
    expect(status).toContain("ops-topbar");
    expect(status).toContain("ops-menu-button");
    const rail = read("../../components/layout/NavRail.tsx");
    expect(rail).toContain("nav-rail");
    expect(rail).toContain("DESKTOP_RAIL_NAV");
    const drawer = read("../../components/layout/DrawerMenu.tsx");
    expect(drawer).toContain("DRAWER_NAV");
    expect(drawer).toContain("drawer-dev-tools");
  });

  it("operations workspace: focus mode preserved for single camera", () => {
    const ops = read("../../components/operations/OperationsWorkspace.tsx");
    expect(ops).toContain("ops-workspace");
    expect(ops).toContain("ops-focus");
    expect(ops).toContain('search.get("camera")');
    expect(ops).toContain("opsHref");
    expect(ops).toContain("CameraOpsPanel");
    expect(ops).toContain("CameraStage");
    expect(ops).toContain('dir="ltr"');
    expect(ops).toContain("lg:grid-cols-[minmax(0,1.65fr)_minmax(18rem,1fr)]");
    expect(ops).toContain("overflow-hidden");

    const panel = read("../../components/operations/CameraOpsPanel.tsx");
    for (const id of ["activity", "events", "rules"]) {
      expect(panel).toContain(`"${id}"`);
    }
    expect(panel).not.toContain('"metrics"');
    expect(panel).not.toContain('"zones"');
    expect(panel).not.toContain('tab === "settings"');
    expect(panel).toContain("ActivityPanel");
    expect(panel).toContain("camera-overflow-menu");
    expect(panel).toContain("rule-create");
    expect(panel).toContain("ops-panel-back");
    expect(panel).toContain("EventDetailView");
    expect(panel).toContain("RuleWizard");
    expect(panel).toContain("embedded");
    expect(panel).not.toContain("camera-tab-zones");
    expect(panel).not.toContain("CameraMetricsPanel");
    expect(panel).not.toContain("activityToday");
    expect(panel).toContain("fullWidth");
    expect(panel).not.toContain(`/rules/new?cameraId=`);
    expect(read("../../components/operations/ops-url.ts")).toContain('label: "פעילות"');
    expect(read("../../components/operations/ActivityPanel.tsx")).toContain("camera-tab-activity");
    expect(read("../../components/operations/ActivityPanel.tsx")).toContain("MetricWizard");
    expect(read("../../components/metrics/wizard/MetricWizard.tsx")).toContain("metric-wizard");
    expect(read("../../lib/vision-capabilities.ts")).toContain("VEHICLE_CLASSES");

    const stage = read("../../components/operations/CameraStage.tsx");
    expect(stage).toContain("ops-camera-stage");

    const card = read("../../components/operations/CameraOpsCard.tsx");
    expect(card).toContain("ops-camera-card");
    expect(card).toContain("aspect-video");
  });

  it("experience workspace keeps the live player, alert feed, and evidence inspector", () => {
    const control = read("../../components/control/ControlMonitoringWorkspace.tsx");
    const stage = read("../../components/experience/ExperienceStage.tsx");
    const alerts = read("../../components/experience/ExperienceAlerts.tsx");
    expect(control).toContain("control-workspace");
    expect(stage).toContain("video-wall");
    expect(stage).toContain("camera-toolbar");
    expect(stage).toContain("back-to-cameras");
    expect(stage).toContain("wall-layout-${option.id}");
    expect(stage).not.toContain("x2-filmstrip");
    expect(stage).not.toContain("activity-timeline");
    expect(stage).not.toContain("timeline-marker");
    expect(control).toContain("scopedCameraId");
    expect(control).not.toContain("analyticsOpen");
    expect(alerts).toContain("live-alert-feed");
    expect(control).toContain("AlertEvidencePanel");
    expect(control).not.toContain("EventResolveDialog");
    expect(control).not.toContain("claim(");
    expect(control).not.toContain("in_progress");
    expect(control).not.toContain("OperationalStatusStrip");
  });

  it("cameras management list replaces promotional grid as primary /cameras", () => {
    const list = read("cameras/page.tsx");
    expect(list).toContain("CamerasManagement");
    expect(list).toContain("legacyCameraToOps");
    expect(list).toContain("router.replace");
    const detail = read("cameras/[id]/page.tsx");
    expect(detail).toContain("legacyCameraToOps");
  });

  it("more page keeps settings + flag-gated dev tools", () => {
    const src = read("more/page.tsx");
    expect(src).toContain("NAV_SETTINGS");
    expect(src).toContain("availableDevTools");
    expect(src).toContain("more-dev-tools");
    expect(src).not.toContain("NAV_RULES");
  });

  it("six workspaces routes exist", () => {
    expect(existsSync(resolve(__dirname, "page.tsx"))).toBe(true);
    expect(existsSync(resolve(__dirname, "events/page.tsx"))).toBe(true);
    expect(existsSync(resolve(__dirname, "cameras/page.tsx"))).toBe(true);
    expect(existsSync(resolve(__dirname, "investigation/page.tsx"))).toBe(true);
    expect(existsSync(resolve(__dirname, "activity/page.tsx"))).toBe(true);
    expect(existsSync(resolve(__dirname, "admin/page.tsx"))).toBe(true);
  });

  it("insights / rules / settings pages remain available", () => {
    expect(read("insights/page.tsx")).toContain("insights-kpis");
    expect(read("rules/page.tsx")).toContain("RuleCard");
    expect(read("settings/page.tsx")).toContain("settingsSystem");
  });

  it("ops-url helpers are pure and cover deep links", () => {
    const src = read("../../components/operations/ops-url.ts");
    expect(src).toContain("opsHref");
    expect(src).toContain("parseOpsTab");
    expect(src).toContain("legacyCameraToOps");
    expect(src).toContain('"activity"');
    expect(src).not.toContain('id: "metrics"');
  });

  it("shared primitives still exist", () => {
    for (const f of ["Button", "Tabs", "Chip", "KpiCard", "ConfirmDialog", "BarChart"]) {
      expect(existsSync(join(root, "src/components/ui", `${f}.tsx`))).toBe(true);
    }
  });

  it("graphite tokens are defined without orange glass ambient", () => {
    const css = read("../../app/globals.css");
    expect(css).toContain("--background: #0d0e0f");
    expect(css).toContain("--surface: #141516");
    expect(css).toContain("--header: #18191a");
    expect(css).toContain("--primary-action: #3e7772");
    expect(css).toContain("--critical: #e53935");
    expect(css).not.toContain("#ff6a2b");
  });
});
