import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

describe("video lab UI", () => {
  it("page wires upload simulation workspace and progressive events", () => {
    const src = readFileSync(resolve(__dirname, "page.tsx"), "utf8");
    expect(src).toContain("api.videoLab.upload");
    expect(src).toContain("api.videoLab.simulate");
    expect(src).toContain("api.videoLab.analyze");
    expect(src).toContain("api.videoLab.getJob");
    expect(src).toContain("api.videoLab.getSimulation");
    expect(src).toContain("analysisProgress");
    expect(src).toContain("SimulationStage");
    expect(src).toContain("RuleWizard");
    expect(src).toContain("willSearch");
    expect(src).toContain("canAnalyze");
    expect(src).toContain("labHref");
    expect(src).toContain("returnTo");
    expect(src).toContain("syncUrl");
    expect(src).toContain("video-lab-results");
    expect(src).toContain("lab=1");
    expect(src).toContain("runId");
    expect(src).toContain("VideoLabInner");
    expect(src).toContain("execution_provider");
    expect(src).toContain("צייר אזור");
    expect(src).not.toContain("jumpToFrame");
    expect(src).not.toContain("BestFrameCard");
  });

  it("event detail can return to video lab run", () => {
    const page = readFileSync(resolve(__dirname, "../../events/[id]/page.tsx"), "utf8");
    const detail = readFileSync(
      resolve(__dirname, "../../../../components/events/EventDetailView.tsx"),
      "utf8",
    );
    expect(page).toContain("returnTo");
    expect(detail).toContain("backToVideoLabRun");
    expect(detail).toContain("video_lab_asset_id");
    expect(detail).toContain("video_lab_run_id");
  });

  it("events list preserves returnTo for lab navigation", () => {
    const src = readFileSync(resolve(__dirname, "../../events/page.tsx"), "utf8");
    const workspace = readFileSync(
      resolve(__dirname, "../../../../components/events/EventWorkspace.tsx"),
      "utf8",
    );
    expect(src).toContain("returnTo");
    expect(src).toContain("/dev/video-lab");
    expect(src).toContain("labReturnTo");
    expect(workspace).toContain("backToVideoLabRun");
  });
});
