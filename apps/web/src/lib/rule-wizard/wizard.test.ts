import { describe, expect, it } from "vitest";
import { describeRule, ruleSentence } from "@/lib/rule-describe";
import {
  ACTIONS,
  OBJECTS,
  availableObjects,
  isCombinationSupported,
  objectForClasses,
  ruleWizardObjectForClasses,
  spatialRequirement,
} from "@/lib/rule-wizard/config";
import {
  FULL_FRAME_PLACEHOLDER_ID,
  FULL_FRAME_POINTS,
  isFullFramePoints,
  previewRule,
  ruleToWizard,
  suggestRuleName,
  wizardToRule,
} from "@/lib/rule-wizard/convert";
import { computeSteps, firstIncompleteStep, stepError } from "@/lib/rule-wizard/steps";
import { DEFAULT_WIZARD_STATE, type RuleWizardState } from "@/lib/rule-wizard/types";
import type { Rule, Zone } from "@/lib/types";

const names = {
  cameraName: (id: string | null | undefined) => (id === "cam_1" ? "שער ראשי" : "—"),
  zoneName: (id: string | null | undefined) => (id === "z_store" ? "מחסן" : id === "z_full" ? "כל שדה הראייה" : "—"),
  lineName: (id: string | null | undefined) => (id === "l_gate" ? "שער כניסה" : "—"),
  isFullFrameZone: (id: string | null | undefined) => id === "z_full",
  directionLabel: (lineId: string | null | undefined, dir: string | null | undefined) =>
    dir === "a_to_b" ? "כניסה" : dir === "b_to_a" ? "יציאה" : null,
};

const fullFrameZone: Zone = {
  id: "z_full",
  camera_id: "cam_1",
  name: "כל שדה הראייה",
  kind: "polygon",
  points: FULL_FRAME_POINTS,
  enabled: true,
  created_at: "",
};

function asRule(payload: ReturnType<typeof wizardToRule>, id = "r1"): Rule {
  return { id, ...payload, last_triggered_at: null, created_at: "", updated_at: "" };
}

function state(partial: Partial<RuleWizardState> = {}): RuleWizardState {
  return { ...DEFAULT_WIZARD_STATE, cameraId: "cam_1", ...partial };
}

// ---------------------------------------------------------------------------

describe("config", () => {
  it("has the seven user-facing actions and capability-driven objects without technical names", () => {
    expect(ACTIONS.map((a) => a.label)).toEqual([
      "זוהה במצלמה",
      "נכנס לאזור",
      "יצא מאזור",
      "נמצא באזור",
      "נשאר באזור זמן מסוים",
      "חצה קו",
      "הכמות עברה סף",
    ]);
    expect(OBJECTS.map((o) => o.label)).toEqual([
      "אדם",
      "כלי רכב",
      "מכונית",
      "משאית",
      "אוטובוס",
      "אופנוע",
      "אופניים",
    ]);
    expect(availableObjects(null).map((o) => o.id)).toEqual(["person", "vehicle"]);
    expect(availableObjects(null).map((o) => o.label)).toEqual(["אדם", "כלי רכב"]);
    for (const a of ACTIONS) {
      for (const token of ["zone_presence", "line_cross", "count_threshold", "a_to_b"]) {
        expect(`${a.label} ${a.description}`).not.toContain(token);
      }
    }
  });

  it("maps the vehicle group to the vehicle family classes and back", () => {
    expect(objectForClasses(["car", "truck", "bus", "motorcycle", "bicycle"])).toBe("vehicle");
    expect(ruleWizardObjectForClasses(["motorcycle", "car", "bus", "truck"])).toBe("vehicle");
    expect(objectForClasses(["truck"])).toBe("truck");
    expect(objectForClasses(["dog"])).toBeNull();
  });

  it("coarsens detailed vehicle subclasses to vehicle in the Rule Wizard", () => {
    expect(ruleWizardObjectForClasses(["truck"])).toBe("vehicle");
    expect(ruleWizardObjectForClasses(["car", "bus"])).toBe("vehicle");
    expect(ruleWizardObjectForClasses(["person"])).toBe("person");
    expect(ruleWizardObjectForClasses(["dog"])).toBeNull();
  });

  it("only offers person and vehicle in the Rule Wizard", () => {
    expect(isCombinationSupported("line_cross", "vehicle")).toBe(true);
    expect(availableObjects("count").map((o) => o.id)).toEqual(["person", "vehicle"]);
    expect(availableObjects(null).map((o) => o.id)).not.toContain("truck");
    expect(availableObjects(null).map((o) => o.id)).not.toContain("car");
  });
});

// ---------------------------------------------------------------------------

describe("computeSteps — security + legacy flows", () => {
  it("new camera-scoped create starts at scenario", () => {
    const s = state({ cameraLocked: true });
    expect(computeSteps(s)).toEqual(["scenario", "object", "place", "conditions", "review"]);
  });

  it("legacy detected: object → action → place → when → summary", () => {
    const s = state({ action: "detected", object: "vehicle" });
    expect(computeSteps(s)).toEqual(["object", "action", "place", "conditions", "review"]);
  });

  it("without camera and unlocked: starts with camera selection", () => {
    expect(computeSteps(state({ cameraId: null, cameraLocked: false, action: "detected", object: "person" }))[0]).toBe(
      "camera",
    );
  });

  it("includes count mode, place and details for count rules", () => {
    const s = state({ action: "count", object: "truck", countMode: "line" });
    expect(computeSteps(s)).toEqual(["object", "action", "count_mode", "place", "details", "conditions", "review"]);
    expect(spatialRequirement("count", "zone")).toBe("zone");
    expect(spatialRequirement("count", "zone_exit")).toBe("zone");
    expect(spatialRequirement("count", "line")).toBe("line");
  });

  it("zone enter needs place but not details", () => {
    expect(computeSteps(state({ action: "zone_enter", object: "person" }))).toEqual([
      "object",
      "action",
      "place",
      "conditions",
      "review",
    ]);
  });

  it("never includes template/method/outcome steps", () => {
    const steps = computeSteps(state({ action: "line_cross", object: "truck", countMode: null }));
    expect(steps).not.toContain("method");
    expect(steps).not.toContain("template");
    expect(steps).not.toContain("outcome");
    expect(steps).not.toContain("details");
    expect(steps).toContain("place");
  });

  it("gives contextual Hebrew validation messages", () => {
    expect(stepError(state({ cameraId: null, cameraLocked: false, action: "detected" }), "camera")).toBe(
      "יש לבחור מצלמה כדי להמשיך.",
    );
    expect(stepError(state({ action: "zone_enter" }), "place")).toBe("יש לבחור אזור כדי להמשיך.");
    expect(stepError(state({ action: "line_cross" }), "place")).toBe(
      "סמנו קו, בחרו כיוון מעבר, ולחצו «שמור והמשך».",
    );
    expect(stepError(state({ action: "dwell", durationSeconds: 0 }), "details")).toBe("יש להזין זמן שהייה גדול מאפס.");
    expect(stepError(state({ action: "count", countThreshold: 0 }), "details")).toBe("יש להזין כמות של לפחות 1.");
    expect(stepError(state({ schedule: { mode: "custom", from: "08:00", to: "18:00", days: [] } }), "conditions")).toBe(
      "יש לבחור לפחות יום אחד.",
    );
    expect(firstIncompleteStep(state({ action: "zone_enter", object: "person", zoneId: "z_store" }))).toBeNull();
  });
});

// ---------------------------------------------------------------------------

describe("wizardToRule — required flows", () => {
  it("line_cross vehicle with direction → stores VEHICLE family filter", () => {
    const s = state({ action: "line_cross", object: "vehicle", lineId: "l_gate", direction: "a_to_b" });
    expect(firstIncompleteStep(s)).toBeNull();
    const payload = wizardToRule(s, { name: suggestRuleName(s, names) });
    expect(payload.name).toBe("כלי רכב חוצה שער כניסה — כניסה");
    expect(payload.conditions).toMatchObject({
      object_classes: [],
      object_families: ["VEHICLE"],
      camera_id: "cam_1",
      trigger: "line_cross",
      line_id: "l_gate",
      direction: "a_to_b",
    });
  });

  it("אדם נכנס למחסן", () => {
    const s = state({ action: "zone_enter", object: "person", zoneId: "z_store" });
    const p = wizardToRule(s, { name: suggestRuleName(s, names) });
    expect(p.name).toBe("אדם נכנס למחסן");
    expect(p.conditions).toMatchObject({
      object_classes: [],
      object_families: ["PERSON"],
      camera_id: "cam_1",
      trigger: "zone_enter",
      zone_id: "z_store",
    });
    expect(describeRule(asRule(p), names).when).toMatch(/אדם|PERSON|נכנס/);
  });

  it("dwell 30 seconds → min_duration_seconds", () => {
    const s = state({ action: "dwell", object: "person", zoneId: "z_store", durationSeconds: 30 });
    const p = wizardToRule(s, { name: suggestRuleName(s, names) });
    expect(p.name).toBe("אדם נשאר במחסן 30 שניות");
    expect(p.conditions.trigger).toBe("dwell");
    expect(p.conditions.min_duration_seconds).toBe(30);
    expect(describeRule(asRule(p), names).when).toBe('אדם שוהה ב"מחסן" יותר מ־30 שניות');
  });

  it("line crossing with vehicle group and named direction", () => {
    const s = state({ action: "line_cross", object: "vehicle", lineId: "l_gate", direction: "b_to_a" });
    const p = wizardToRule(s);
    expect(p.conditions.object_families).toEqual(["VEHICLE"]);
    expect(p.conditions.object_classes).toEqual([]);
    expect(p.conditions.direction).toBe("b_to_a");
  });

  it("count: at least 5 trucks leaving a zone within 10 minutes", () => {
    const s = state({
      action: "count",
      object: "truck",
      countMode: "zone_exit",
      zoneId: "z_store",
      countThresholdEnabled: true,
      countThreshold: 5,
      countWindowSeconds: 600,
    });
    const p = wizardToRule(s);
    expect(p.conditions).toMatchObject({
      trigger: "count_threshold",
      zone_id: "z_store",
      aggregation: expect.objectContaining({ count_on: "zone_exit", threshold: 5 }),
    });
    expect(describeRule(asRule(p), names).when).toBe('לפחות 5 משאיות יוצאות מ"מחסן" בתוך 10 דקות');
    expect(ruleToWizard(asRule(p)).countMode).toBe("zone_exit");
  });

  it("count: at least 5 trucks crossing a line within 10 minutes", () => {
    const s = state({
      action: "count",
      object: "truck",
      countMode: "line",
      lineId: "l_gate",
      countThresholdEnabled: true,
      countThreshold: 5,
      countWindowSeconds: 600,
    });
    const p = wizardToRule(s, { name: suggestRuleName(s, names) });
    expect(p.name).toBe("ספירת משאיות — שער כניסה");
    expect(p.conditions).toMatchObject({
      trigger: "count_threshold",
      line_id: "l_gate",
      operator: "gte",
      threshold: 5,
      count: 5,
      aggregation_window_seconds: 600,
    });
    expect(describeRule(asRule(p), names).when).toBe('לפחות 5 משאיות חוצות את "שער כניסה" בתוך 10 דקות');
  });

  it("count without a threshold records running_count on the underlying trigger", () => {
    const s = state({ action: "count", object: "vehicle", countMode: "zone", zoneId: "z_store", countThresholdEnabled: false });
    expect(wizardToRule(s).conditions.trigger).toBe("zone_enter");
    expect(wizardToRule(s).conditions.running_count).toBe(true);
    const l = state({ action: "count", object: "vehicle", countMode: "line", lineId: "l_gate", countThresholdEnabled: false });
    const lc = wizardToRule(l).conditions;
    expect(lc.trigger).toBe("line_cross");
    expect(lc.running_count).toBe(true);
    expect(lc.threshold).toBeUndefined();
    expect(ruleToWizard(asRule(wizardToRule(l))).action).toBe("count");
    expect(ruleToWizard(asRule(wizardToRule(l))).countThresholdEnabled).toBe(false);
  });

  it("'detected' uses the full-frame zone with zero presence time", () => {
    const s = state({ action: "detected", object: "vehicle", zoneId: "z_full" });
    const p = wizardToRule(s, { name: suggestRuleName(s, names) });
    expect(p.name).toBe("כלי רכב זוהה במצלמה");
    expect(p.conditions).toMatchObject({ trigger: "zone_presence", zone_id: "z_full", min_duration_seconds: 0 });
    expect(describeRule(asRule(p), names).when).toBe("כלי רכב זוהה במצלמה");
    expect(isFullFramePoints(FULL_FRAME_POINTS)).toBe(true);
    expect(isFullFramePoints([[0.1, 0.1], [0.9, 0.1], [0.9, 0.9], [0.1, 0.9]])).toBe(false);
  });

  it("schedule: always → omitted; custom hours + days → schedule block; midnight crossing allowed", () => {
    expect(wizardToRule(state({ action: "detected", object: "person", zoneId: "z_full" })).conditions.schedule).toBeUndefined();
    const s = state({
      action: "detected",
      object: "person",
      zoneId: "z_full",
      schedule: { mode: "custom", from: "22:00", to: "06:00", days: [6, 0, 1, 2, 3] },
    });
    expect(wizardToRule(s).conditions.schedule).toEqual({ from: "22:00", to: "06:00", days: [6, 0, 1, 2, 3] });
    const overnight = state({
      action: "detected",
      object: "person",
      zoneId: "z_full",
      schedule: { mode: "custom", from: "22:00", to: "06:00", days: null },
    });
    expect(wizardToRule(overnight).conditions.schedule).toEqual({ from: "22:00", to: "06:00" });
  });

  it("outcome: create_event always, push only when notify is on", () => {
    const s = state({ action: "zone_enter", object: "person", zoneId: "z_store" });
    expect(wizardToRule(s).actions).toEqual([{ type: "create_event" }]);
    expect(wizardToRule({ ...s, outcome: { createEvent: true, notify: true } }).actions).toEqual([
      { type: "create_event" },
      { type: "push_notification" },
    ]);
  });
});

// ---------------------------------------------------------------------------

describe("ruleToWizard — editing round-trip", () => {
  const cases: Partial<RuleWizardState>[] = [
    { action: "zone_enter", object: "person", zoneId: "z_store" },
    { action: "zone_exit", object: "vehicle", zoneId: "z_store" },
    { action: "zone_presence", object: "person", zoneId: "z_store" },
    { action: "dwell", object: "person", zoneId: "z_store", durationSeconds: 45 },
    { action: "line_cross", object: "vehicle", lineId: "l_gate", direction: "a_to_b" },
    { action: "detected", object: "vehicle", zoneId: "z_full" },
    {
      action: "count",
      object: "vehicle",
      countMode: "line",
      lineId: "l_gate",
      direction: "any",
      countThreshold: 7,
      countWindowSeconds: 300,
    },
    {
      action: "count",
      object: "vehicle",
      countMode: "zone_exit",
      zoneId: "z_store",
      countThreshold: 5,
      countWindowSeconds: 600,
    },
    {
      action: "count",
      object: "person",
      countMode: "zone",
      zoneId: "z_store",
      countThreshold: 10,
      countWindowSeconds: 600,
    },
    {
      action: "zone_enter",
      object: "person",
      zoneId: "z_store",
      schedule: { mode: "custom", from: "22:00", to: "06:00", days: [4, 5] },
      outcome: { createEvent: true, notify: true },
      enabled: false,
      cooldownSeconds: 120,
    },
  ];

  for (const partial of cases) {
    it(`round-trips ${partial.action}${partial.countMode ? `/${partial.countMode}` : ""}`, () => {
      const original = state({ ...partial, name: "חוק לבדיקה" });
      const payload = wizardToRule(original);
      const back = ruleToWizard(asRule(payload), { zones: [fullFrameZone] });
      const again = wizardToRule(back);
      expect(again).toEqual(payload);
      expect(back.action).toBe(original.action);
      expect(back.object).toBe(original.object);
      expect(back.legacy).toBeNull();
      expect(back.name).toBe("חוק לבדיקה");
    });
  }

  it("preserves settings the wizard cannot express and explains them", () => {
    const legacyRule: Rule = {
      id: "r_legacy",
      name: "ישן",
      enabled: true,
      cooldown_seconds: 0,
      actions: [{ type: "create_event" }],
      conditions: {
        object_classes: ["dog"],
        camera_id: "cam_1",
        zone_id: "z_store",
        trigger: "zone_presence",
        min_duration_seconds: 12,
      },
      last_triggered_at: null,
      created_at: "",
      updated_at: "",
    };
    const w = ruleToWizard(legacyRule, { zones: [] });
    expect(w.action).toBe("zone_presence");
    expect(w.object).toBeNull();
    expect(w.legacy?.objectClasses).toEqual(["dog"]);
    expect(w.legacy?.presenceDurationSeconds).toBe(12);
    expect(w.legacy?.notes.length).toBe(2);
    const p = wizardToRule(w);
    expect(p.conditions.object_classes).toEqual(["dog"]);
    expect(p.conditions.min_duration_seconds).toBe(12);
  });

  it("keeps a non-default count operator", () => {
    const r = asRule(
      wizardToRule(state({ action: "count", object: "person", countMode: "zone", zoneId: "z_store", countThreshold: 3 })),
    );
    r.conditions.operator = "gt";
    r.conditions.aggregation = { ...r.conditions.aggregation, operator: "gt" };
    const w = ruleToWizard(r);
    expect(w.legacy?.countOperator).toBe("gt");
    expect(wizardToRule(w).conditions.operator).toBe("gt");
  });

  it("infers legacy rules without an explicit trigger", () => {
    const r = asRule(wizardToRule(state({ action: "line_cross", object: "car", lineId: "l_gate" })));
    delete r.conditions.trigger;
    expect(ruleToWizard(r).action).toBe("line_cross");
  });
});

// ---------------------------------------------------------------------------

describe("preview", () => {
  it("is null before the rule has an action and object", () => {
    expect(previewRule(state({}))).toBeNull();
    expect(previewRule(state({ action: "zone_enter" }))).toBeNull();
  });

  it("'detected' previews as 'זוהה במצלמה' before the full-frame zone exists", () => {
    const r = previewRule(state({ action: "detected", object: "vehicle" })) as Rule;
    expect(r.conditions.zone_id).toBe(FULL_FRAME_PLACEHOLDER_ID);
    const d = describeRule(r, { ...names, isFullFrameZone: (id) => id === FULL_FRAME_PLACEHOLDER_ID });
    expect(d.when).toBe("כלי רכב זוהה במצלמה");
  });

  it("uses the shared description utility and reads as one sentence", () => {
    const s = state({ action: "line_cross", object: "vehicle", lineId: "l_gate", direction: "a_to_b" });
    const r = previewRule(s);
    expect(r).not.toBeNull();
    expect(ruleSentence(r as Rule, names)).toBe(
      'כאשר כלי רכב חוצה את "שער כניסה" בכיוון כניסה במצלמת "שער ראשי" — צור אירוע.',
    );
  });

  it("count threshold preview reads as a natural sentence", () => {
    const s = state({
      action: "count",
      object: "vehicle",
      countMode: "line",
      lineId: "l_gate",
      countThresholdEnabled: true,
      countThreshold: 5,
      countWindowSeconds: 600,
    });
    expect(describeRule(previewRule(s) as Rule, names).when).toBe('לפחות 5 רכבים חוצים את "שער כניסה" בתוך 10 דקות');
  });
});
