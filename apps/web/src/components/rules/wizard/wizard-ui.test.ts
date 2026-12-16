import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { opsHref } from "@/components/operations/ops-url";
import { SECURITY_SCENARIOS } from "@/lib/rule-wizard/scenarios";
import { computeSteps, stepError } from "@/lib/rule-wizard/steps";
import { DEFAULT_WIZARD_STATE } from "@/lib/rule-wizard/types";
import { wizardToRule } from "@/lib/rule-wizard/convert";

const root = join(__dirname, "..", "..", "..");
const read = (p: string) => readFileSync(join(root, p), "utf8");

describe("rule wizard UI — Phase 3.3.5C security scenarios", () => {
  it("edit page still uses RuleWizard; /rules/new redirects to camera", () => {
    expect(read("app/(shell)/rules/[id]/page.tsx")).toContain('mode="edit"');
    const neu = read("app/(shell)/rules/new/page.tsx");
    expect(neu).toContain("createRule=1");
    expect(neu).toContain("router.replace");
    expect(neu).not.toContain("RuleWizard");
  });

  it("the old technical rule form is gone", () => {
    expect(existsSync(join(root, "components/rules/RuleBuilderForm.tsx"))).toBe(false);
    expect(existsSync(join(root, "lib/rule-builder.ts"))).toBe(false);
  });

  it("production create starts with security scenario (no camera step when locked)", () => {
    const steps = computeSteps({
      ...DEFAULT_WIZARD_STATE,
      cameraId: "cam_1",
      cameraLocked: true,
    });
    expect(steps[0]).toBe("scenario");
    expect(steps).not.toContain("camera");
    expect(steps).toContain("object");
    expect(steps).toContain("place");
    expect(steps).toContain("conditions");
    expect(steps).toContain("review");
  });

  it("create catalog offers five scenarios (dwell unified; vehicle dwell is legacy-only)", () => {
    const src = read("components/rules/wizard/steps-security.tsx");
    const catalog = read("lib/rule-wizard/scenarios.ts");
    expect(SECURITY_SCENARIOS).toHaveLength(5);
    expect(SECURITY_SCENARIOS.map((s) => s.id)).not.toContain("vehicle_passage_dwell");
    expect(SECURITY_SCENARIOS.map((s) => s.id)).toContain("extended_presence");
    expect(src).toContain("SECURITY_SCENARIOS");
    expect(src).toContain("wizard-scenario-");
    expect(catalog).toContain("vehicle_passage_dwell"); // still resolvable for edit
    for (const sc of SECURITY_SCENARIOS) {
      expect(catalog).toContain(sc.id);
      expect(catalog).toContain(sc.labelHe);
    }
  });

  it("camera-scoped ops embed uses presetCameraId and createRule deep link", () => {
    const panel = read("components/operations/CameraOpsPanel.tsx");
    expect(panel).toContain("presetCameraId={camera.id}");
    expect(panel).toContain('createRule');
    expect(panel).toContain("rule-create");
  });

  it("zones and lines can be created inline without leaving the wizard", () => {
    const src = read("components/rules/wizard/StepPlace.tsx");
    expect(src).toContain("InlineZoneCreator");
    expect(src).toContain("PlaceLineSetup");
    expect(src).toContain("PolygonEditor");
    expect(src).toContain("api.zones.create");
    expect(src).toContain("כל שדה הראייה");
  });

  it("never shows raw trigger identifiers in Hebrew UI copy chunks", () => {
    const wizardFiles = [
      "components/rules/wizard/steps-security.tsx",
      "components/rules/wizard/steps-details.tsx",
      "components/rules/wizard/StepPlace.tsx",
      "components/rules/wizard/StepReview.tsx",
    ];
    for (const file of wizardFiles) {
      const src = read(file);
      const literals = src.match(/["'`][^"'`\n]*[א-ת][^"'`\n]*["'`]/g) ?? [];
      const jsxText = src.match(/>[^<>{}\n]*[א-ת][^<>{}\n]*</g) ?? [];
      for (const chunk of [...literals, ...jsxText]) {
        for (const token of ["a_to_b", "b_to_a", "zone_presence", "line_cross", "count_threshold", "appeared_inside"]) {
          // appeared_inside may appear in explanatory Hebrew copy — allow only in security entry mode description
          if (token === "appeared_inside" && file.includes("steps-security")) continue;
          expect(chunk, `${file}: ${chunk}`).not.toContain(token);
        }
      }
    }
  });

  it("has no push notification exposure; save activates", () => {
    const wizard = read("components/rules/wizard/RuleWizard.tsx");
    const details = read("components/rules/wizard/steps-details.tsx");
    expect(wizard).toContain("שמור והפעל");
    expect(wizard).not.toContain("שלח התראה");
    expect(details).not.toContain("שלח התראה");
    expect(details).toContain("wizard-severity");
  });

  it("review includes live draft test panel", () => {
    const review = read("components/rules/wizard/StepReview.tsx");
    expect(review).toContain("RuleTestPanel");
    expect(review).toContain("סיכום ובדיקה");
    const test = read("components/rules/wizard/RuleTestPanel.tsx");
    expect(test).toContain("api.ruleTest.start");
    expect(test).toContain("לא נצפה אירוע תואם במהלך הבדיקה");
  });

  it("scenario mapping produces engine triggers without running_count for security", () => {
    const payload = wizardToRule({
      ...DEFAULT_WIZARD_STATE,
      cameraId: "cam_1",
      scenarioId: "restricted_area_intrusion",
      entryMode: "outside_to_inside",
      objectMode: "family",
      objectFamilies: ["PERSON"],
      zoneId: "zone_1",
      name: "בדיקה",
    });
    expect(payload.conditions.trigger).toBe("zone_enter");
    expect(payload.conditions.scenario_id).toBe("restricted_area_intrusion");
    expect(payload.conditions.running_count).toBeFalsy();
    expect(payload.actions.every((a) => a.type !== "push_notification")).toBe(true);
  });

  it("after-hours requires custom schedule", () => {
    const state = {
      ...DEFAULT_WIZARD_STATE,
      cameraId: "cam_1",
      scenarioId: "after_hours_activity" as const,
      objectFamilies: ["PERSON"] as Array<"PERSON" | "VEHICLE">,
      useFullFrame: true,
      schedule: { mode: "always" as const },
    };
    expect(stepError(state, "conditions")).toMatch(/שעות/);
  });

  it("Video Lab still embeds RuleWizard with presetCameraId", () => {
    const lab = read("app/(shell)/dev/video-lab/page.tsx");
    expect(lab).toContain("RuleWizard");
    expect(lab).toContain("presetCameraId");
    expect(lab).toContain("embedded");
  });

  it("opsHref helper builds camera-preselected rule entry points", () => {
    expect(opsHref("cam_x", "rules")).toContain("camera=cam_x");
    expect(opsHref("cam_x", "rules")).toContain("tab=rules");
  });

  it("global rules management page no longer links to standalone /rules/new wizard", () => {
    const page = read("app/(shell)/rules/page.tsx");
    expect(page).not.toContain('href="/rules/new"');
    expect(page).toContain("מעבר למצלמות");
  });
});
