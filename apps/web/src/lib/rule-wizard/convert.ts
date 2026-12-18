/**
 * Conversions between RuleWizardState and Rule Engine schema.
 * Phase 3.3.5C: security scenarios map onto existing triggers; legacy paths preserved.
 */
import { OBJECT_BY_ID, ruleWizardObjectForClasses, verb } from "@/lib/rule-wizard/config";
import {
  SCENARIO_BY_ID,
  isSecurityScenarioId,
  scenarioLabelHe,
  scenarioMapsToTrigger,
  type IntrusionEntryMode,
} from "@/lib/rule-wizard/scenarios";
import { DEFAULT_WIZARD_STATE, type LegacyInfo, type RuleWizardState, type WizardActionId, type WizardSeverity } from "@/lib/rule-wizard/types";
import { objectClassHe } from "@/lib/format";
import type { Rule, RuleAction, RuleConditions, Zone } from "@/lib/types";

export type RulePayload = {
  name: string;
  enabled: boolean;
  conditions: RuleConditions;
  actions: RuleAction[];
  cooldown_seconds: number;
};

export const FULL_FRAME_ZONE_NAME = "כל שדה הראייה";
export const FULL_FRAME_PLACEHOLDER_ID = "__full_frame__";
export const FULL_FRAME_POINTS: number[][] = [
  [0, 0],
  [1, 0],
  [1, 1],
  [0, 1],
];

export function isFullFramePoints(points: number[][] | undefined | null, tolerance = 0.02): boolean {
  if (!points || points.length !== 4) return false;
  const xs = points.map((p) => p[0]);
  const ys = points.map((p) => p[1]);
  return (
    Math.min(...xs) <= tolerance &&
    Math.min(...ys) <= tolerance &&
    Math.max(...xs) >= 1 - tolerance &&
    Math.max(...ys) >= 1 - tolerance
  );
}

export function isFullFrameZone(zone: Pick<Zone, "points"> | null | undefined): boolean {
  return Boolean(zone && isFullFramePoints(zone.points));
}

export function findFullFrameZone(zones: Zone[], cameraId: string): Zone | null {
  return zones.find((z) => z.camera_id === cameraId && isFullFrameZone(z)) ?? null;
}

function isAllDay(from: string, to: string): boolean {
  return from === "00:00" && (to === "23:59" || to === "24:00" || to === "00:00");
}

function resolveObjectFilters(state: RuleWizardState): {
  object_classes: string[];
  object_families?: Array<"PERSON" | "VEHICLE">;
} {
  if (state.objectMode === "detailed" && state.objectClasses.length > 0) {
    return { object_classes: [...state.objectClasses] };
  }
  // Explicit wizard object choice (legacy action path + security shortcuts).
  if (state.object === "both") {
    return { object_classes: [], object_families: ["PERSON", "VEHICLE"] };
  }
  if (state.object === "person") {
    return { object_classes: [], object_families: ["PERSON"] };
  }
  if (state.object === "vehicle") {
    return { object_classes: [], object_families: ["VEHICLE"] };
  }
  if (state.object != null) {
    const def = OBJECT_BY_ID[state.object as Exclude<typeof state.object, "both">];
    if (def) return { object_classes: [...def.classes] };
  }
  if (state.objectFamilies.length > 0) {
    return { object_classes: [], object_families: [...state.objectFamilies] };
  }
  if (state.legacy?.objectClasses?.length) {
    return { object_classes: [...state.legacy.objectClasses] };
  }
  return { object_classes: [], object_families: ["PERSON"] };
}

function applySchedule(state: RuleWizardState, conditions: RuleConditions): void {
  if (state.schedule.mode === "custom" && !(isAllDay(state.schedule.from, state.schedule.to) && !state.schedule.days)) {
    conditions.schedule = {
      from: state.schedule.from,
      to: state.schedule.to,
      ...(state.schedule.days && state.schedule.days.length > 0 ? { days: [...state.schedule.days] } : {}),
    };
  }
}

/** Map security scenario wizard state → rule payload. */
function scenarioToRule(state: RuleWizardState, opts: { name?: string }): RulePayload {
  if (!state.scenarioId) throw new Error("scenarioToRule: scenarioId required");
  const sc = SCENARIO_BY_ID[state.scenarioId];
  const trigger = scenarioMapsToTrigger(state.scenarioId, { entryMode: state.entryMode });
  const filters = resolveObjectFilters(state);

  const conditions: RuleConditions = {
    object_classes: filters.object_classes,
    ...(filters.object_families ? { object_families: filters.object_families } : {}),
    camera_id: state.cameraId,
    trigger,
    severity: state.severity,
    scenario_id: state.scenarioId,
    scenario_options: {
      entry_mode: state.entryMode,
      use_full_frame: state.useFullFrame,
    },
  };

  if (trigger === "line_cross") {
    conditions.line_id = state.lineId;
    conditions.direction = state.direction;
  } else {
    conditions.zone_id = state.zoneId;
    if (trigger === "dwell") {
      conditions.min_duration_seconds = state.durationSeconds;
    } else if (trigger === "zone_presence") {
      conditions.min_duration_seconds = 0;
    }
  }

  applySchedule(state, conditions);

  const cooldown =
    trigger === "zone_enter" || trigger === "line_cross"
      ? 0
      : state.cooldownSeconds;

  return {
    name: (opts.name ?? state.name).trim(),
    enabled: state.enabled,
    conditions,
    actions: [{ type: "create_event" }],
    cooldown_seconds: cooldown,
  };
}

/** Legacy action-based mapping (count / zone_exit / etc.). */
function legacyActionToRule(state: RuleWizardState, opts: { name?: string }): RulePayload {
  if (!state.action) throw new Error("wizardToRule: action or scenario is required");

  const filters = resolveObjectFilters(state);
  const conditions: RuleConditions = {
    object_classes: filters.object_classes,
    ...(filters.object_families?.length ? { object_families: filters.object_families } : {}),
    camera_id: state.cameraId,
  };
  if (state.severity) conditions.severity = state.severity;

  switch (state.action) {
    case "detected":
      conditions.trigger = "zone_presence";
      conditions.zone_id = state.zoneId;
      conditions.min_duration_seconds = 0;
      break;
    case "zone_enter":
    case "zone_exit":
      conditions.trigger = state.action;
      conditions.zone_id = state.zoneId;
      break;
    case "zone_presence":
      conditions.trigger = "zone_presence";
      conditions.zone_id = state.zoneId;
      conditions.min_duration_seconds = state.legacy?.presenceDurationSeconds ?? 0;
      break;
    case "dwell":
      conditions.trigger = "dwell";
      conditions.zone_id = state.zoneId;
      conditions.min_duration_seconds = state.durationSeconds;
      break;
    case "line_cross":
      conditions.trigger = "line_cross";
      conditions.line_id = state.lineId;
      conditions.direction = state.direction;
      break;
    case "count": {
      const viaLine = state.countMode === "line";
      const viaExit = state.countMode === "zone_exit";
      if (viaLine) {
        conditions.line_id = state.lineId;
        conditions.direction = state.direction;
      } else {
        conditions.zone_id = state.zoneId;
      }
      if (state.countThresholdEnabled) {
        const operator = state.legacy?.countOperator ?? "gte";
        conditions.trigger = "count_threshold";
        conditions.operator = operator;
        conditions.threshold = state.countThreshold;
        conditions.count = state.countThreshold;
        conditions.aggregation_window_seconds = state.countWindowSeconds;
        conditions.aggregation = {
          metric: "unique_objects",
          window_seconds: state.countWindowSeconds,
          operator,
          threshold: state.countThreshold,
          ...(viaExit ? { count_on: "zone_exit" } : {}),
        };
      } else {
        conditions.trigger = viaLine ? "line_cross" : viaExit ? "zone_exit" : "zone_enter";
        conditions.running_count = true;
        conditions.aggregation = {
          metric: "unique_objects",
          ...(viaExit ? { count_on: "zone_exit" } : {}),
        };
      }
      break;
    }
  }

  applySchedule(state, conditions);

  const actions: RuleAction[] = [{ type: "create_event" }];
  if (state.outcome.notify) actions.push({ type: "push_notification" });

  return {
    name: (opts.name ?? state.name).trim(),
    enabled: state.enabled,
    conditions,
    actions,
    cooldown_seconds: state.cooldownSeconds,
  };
}

export function wizardToRule(state: RuleWizardState, opts: { name?: string } = {}): RulePayload {
  if (state.scenarioId) return scenarioToRule(state, opts);
  return legacyActionToRule(state, opts);
}

export function previewRule(state: RuleWizardState): Rule | null {
  if (!state.scenarioId && !state.action) return null;
  if (!hasAnyObject(state)) return null;
  const effective =
    ((state.scenarioId && SCENARIO_BY_ID[state.scenarioId].geometry === "zone_or_full_frame" && state.useFullFrame) ||
      state.action === "detected") &&
    !state.zoneId
      ? { ...state, zoneId: FULL_FRAME_PLACEHOLDER_ID }
      : state;
  try {
    const payload = wizardToRule(effective);
    return {
      id: "preview",
      name: payload.name,
      enabled: payload.enabled,
      conditions: payload.conditions,
      actions: payload.actions,
      cooldown_seconds: payload.cooldown_seconds,
      last_triggered_at: null,
      created_at: "",
      updated_at: "",
    };
  } catch {
    return null;
  }
}

function hasAnyObject(state: RuleWizardState): boolean {
  if (state.object != null) return true;
  if (state.objectMode === "detailed" && state.objectClasses.length > 0) return true;
  if (state.objectMode === "family" && state.objectFamilies.length > 0 && (state.scenarioId != null || state.action == null)) {
    // Security flow: families chosen on object step. Legacy action path requires explicit object.
    return state.scenarioId != null;
  }
  return Boolean(state.legacy?.objectClasses?.length);
}

export function inferTrigger(c: RuleConditions): string {
  if (c.trigger) return c.trigger;
  if (c.line_id) return "line_cross";
  if (c.threshold != null || c.count != null || c.aggregation_window_seconds || c.aggregation) return "count_threshold";
  return "zone_presence";
}

export type RuleToWizardOptions = {
  zones?: Zone[];
};

function parseSeverity(raw: unknown): WizardSeverity {
  if (raw === "info" || raw === "critical" || raw === "warning") return raw;
  return "warning";
}

export function ruleToWizard(rule: Rule, opts: RuleToWizardOptions = {}): RuleWizardState {
  const c = rule.conditions;
  const trigger = inferTrigger(c);
  const notes: string[] = [];
  const legacy: LegacyInfo = {
    notes,
    objectClasses: null,
    countOperator: null,
    presenceDurationSeconds: null,
    legacyAction: null,
  };

  const families = (c.object_families ?? []).filter((f): f is "PERSON" | "VEHICLE" => f === "PERSON" || f === "VEHICLE");
  const classes = c.object_classes ?? [];
  let objectMode: RuleWizardState["objectMode"] = families.length > 0 && classes.length === 0 ? "family" : "detailed";
  let objectFamilies = families.length ? [...families] : ([] as Array<"PERSON" | "VEHICLE">);
  let objectClasses = [...classes];
  let object: RuleWizardState["object"] = null;

  if (families.length === 2) {
    object = "both";
    objectMode = "family";
  } else if (families.length === 1) {
    object = families[0] === "PERSON" ? "person" : "vehicle";
    objectMode = "family";
  } else {
    const mapped = ruleWizardObjectForClasses(classes);
    object = mapped;
    if (mapped === "person" || mapped === "vehicle") {
      objectMode = "family";
      objectFamilies = mapped === "person" ? ["PERSON"] : ["VEHICLE"];
      objectClasses = [];
    } else if (!mapped && classes.length) {
      legacy.objectClasses = [...classes];
      notes.push(`סוג האובייקט "${classes.map((x) => objectClassHe(x)).join(", ")}" נשמר כפי שהוא.`);
      objectMode = "detailed";
    } else if (mapped) {
      objectMode = "detailed";
      objectClasses = [...classes];
    }
  }

  const scenarioId = isSecurityScenarioId(c.scenario_id) ? c.scenario_id : null;
  const entryMode: IntrusionEntryMode =
    c.scenario_options?.entry_mode === "confirmed_presence" || c.scenario_options?.entry_mode === "outside_to_inside"
      ? c.scenario_options.entry_mode
      : trigger === "zone_presence"
        ? "confirmed_presence"
        : "outside_to_inside";
  const useFullFrame = Boolean(c.scenario_options?.use_full_frame) || (c.zone_id ? isFullFrameZone(opts.zones?.find((z) => z.id === c.zone_id)) : false);

  let action: WizardActionId | null = null;
  let countMode: RuleWizardState["countMode"] = null;
  let countThresholdEnabled = DEFAULT_WIZARD_STATE.countThresholdEnabled;
  let countThreshold = DEFAULT_WIZARD_STATE.countThreshold;
  let countWindowSeconds = DEFAULT_WIZARD_STATE.countWindowSeconds;
  let durationSeconds = DEFAULT_WIZARD_STATE.durationSeconds;

  const zone = c.zone_id ? (opts.zones ?? []).find((z) => z.id === c.zone_id) : undefined;
  const minDur = c.min_duration_seconds ?? 0;

  if (!scenarioId) {
    switch (trigger) {
      case "zone_enter":
      case "zone_exit":
        if (c.running_count) {
          action = "count";
          legacy.legacyAction = "count";
          countMode = trigger === "zone_exit" || c.aggregation?.count_on === "zone_exit" ? "zone_exit" : "zone";
          countThresholdEnabled = false;
        } else {
          action = trigger;
          legacy.legacyAction = trigger;
        }
        break;
      case "dwell":
        action = "dwell";
        legacy.legacyAction = "dwell";
        durationSeconds = minDur > 0 ? minDur : DEFAULT_WIZARD_STATE.durationSeconds;
        break;
      case "line_cross":
        if (c.running_count) {
          action = "count";
          legacy.legacyAction = "count";
          countMode = "line";
          countThresholdEnabled = false;
        } else {
          action = "line_cross";
          legacy.legacyAction = "line_cross";
        }
        break;
      case "count_threshold": {
        action = "count";
        legacy.legacyAction = "count";
        countMode = c.line_id ? "line" : c.aggregation?.count_on === "zone_exit" ? "zone_exit" : "zone";
        countThresholdEnabled = true;
        const threshold = Number(c.threshold ?? c.count ?? c.aggregation?.threshold ?? DEFAULT_WIZARD_STATE.countThreshold);
        countThreshold = Number.isFinite(threshold) && threshold >= 1 ? threshold : DEFAULT_WIZARD_STATE.countThreshold;
        const win = Number(c.aggregation_window_seconds ?? c.aggregation?.window_seconds ?? DEFAULT_WIZARD_STATE.countWindowSeconds);
        countWindowSeconds = Number.isFinite(win) && win >= 1 ? win : DEFAULT_WIZARD_STATE.countWindowSeconds;
        const op = (c.operator ?? c.aggregation?.operator ?? "gte") as NonNullable<LegacyInfo["countOperator"]>;
        if (op !== "gte") {
          legacy.countOperator = op;
          notes.push("תנאי הכמות של חוק זה משתמש בהשוואה מתקדמת שנשמרת כפי שהיא.");
        }
        break;
      }
      default: {
        if (minDur <= 0 && isFullFrameZone(zone)) {
          action = "detected";
          legacy.legacyAction = "detected";
        } else {
          action = "zone_presence";
          legacy.legacyAction = "zone_presence";
          if (minDur > 0) {
            legacy.presenceDurationSeconds = minDur;
            notes.push(`החוק דורש נוכחות של לפחות ${minDur} שניות — ההגדרה נשמרת כפי שהיא.`);
          }
        }
      }
    }
  } else if (trigger === "dwell") {
    durationSeconds = minDur > 0 ? minDur : SCENARIO_BY_ID[scenarioId].defaultDurationSeconds;
  }

  let schedule: RuleWizardState["schedule"] = { mode: "always" };
  if (c.schedule && !(isAllDay(c.schedule.from, c.schedule.to) && !c.schedule.days?.length)) {
    schedule = {
      mode: "custom",
      from: c.schedule.from,
      to: c.schedule.to,
      days: c.schedule.days && c.schedule.days.length > 0 ? [...c.schedule.days] : null,
    };
  }

  const hasLegacyNotes =
    notes.length > 0 ||
    legacy.objectClasses != null ||
    legacy.countOperator != null ||
    legacy.presenceDurationSeconds != null;

  return {
    ...DEFAULT_WIZARD_STATE,
    cameraId: c.camera_id ?? null,
    cameraLocked: Boolean(c.camera_id),
    scenarioId,
    entryMode,
    objectMode,
    objectFamilies,
    objectClasses,
    object,
    action,
    zoneId: c.zone_id ?? null,
    lineId: c.line_id ?? null,
    useFullFrame: useFullFrame && !c.line_id,
    direction: (c.direction as RuleWizardState["direction"]) || "any",
    durationSeconds,
    countMode,
    countThresholdEnabled,
    countThreshold,
    countWindowSeconds,
    schedule,
    severity: parseSeverity(c.severity),
    outcome: { createEvent: true, notify: rule.actions.some((a) => a.type === "push_notification") },
    name: rule.name,
    enabled: rule.enabled,
    cooldownSeconds: rule.cooldown_seconds,
    testVerified: false,
    legacy: hasLegacyNotes ? { ...legacy, legacyAction: action } : null,
  };
}

export type NameContext = {
  zoneName?: (id: string | null | undefined) => string;
  lineName?: (id: string | null | undefined) => string;
  directionLabel?: (lineId: string | null | undefined, direction: string | null | undefined) => string | null;
};

function cleanName(name: string | undefined): string {
  if (!name || name === "—") return "";
  return name.trim();
}

function objectLabel(state: RuleWizardState): { label: string; plural: string; gender: "m" | "f" } {
  if (state.object && state.object !== "both" && OBJECT_BY_ID[state.object]) {
    const o = OBJECT_BY_ID[state.object];
    return { label: o.label, plural: o.plural, gender: o.gender };
  }
  if (state.objectClasses.length === 1 && OBJECT_BY_ID[state.objectClasses[0] as keyof typeof OBJECT_BY_ID]) {
    const o = OBJECT_BY_ID[state.objectClasses[0] as keyof typeof OBJECT_BY_ID];
    return { label: o.label, plural: o.plural, gender: o.gender };
  }
  if (state.object === "both" || (state.objectMode === "family" && state.objectFamilies.length === 2)) {
    return { label: "אדם או רכב", plural: "אובייקטים", gender: "m" };
  }
  if (state.objectMode === "family" && state.objectFamilies.includes("VEHICLE") && !state.objectFamilies.includes("PERSON")) {
    return { label: "כלי רכב", plural: "רכבים", gender: "m" };
  }
  if (state.objectMode === "family" && state.objectFamilies.includes("PERSON") && !state.objectFamilies.includes("VEHICLE")) {
    return { label: "אדם", plural: "אנשים", gender: "m" };
  }
  if (state.legacy?.objectClasses?.length) {
    return {
      label: state.legacy.objectClasses.map((x) => objectClassHe(x)).join(", ") || "אובייקט",
      plural: "אובייקטים",
      gender: "m",
    };
  }
  return { label: "אובייקט", plural: "אובייקטים", gender: "m" };
}

export function suggestRuleName(state: RuleWizardState, ctx: NameContext = {}): string {
  const obj = objectLabel(state);
  const g = obj.gender;
  const zone = cleanName(ctx.zoneName?.(state.zoneId));
  const line = cleanName(ctx.lineName?.(state.lineId));

  if (state.scenarioId) {
    const scLabel = scenarioLabelHe(state.scenarioId) ?? "חוק אבטחה";
    const place = state.useFullFrame ? "שדה ראייה" : zone || line || "";
    return place ? `${scLabel} — ${place}` : `${scLabel} — ${obj.label}`;
  }

  if (!state.action) return "";
  switch (state.action) {
    case "detected":
      return `${obj.label} ${verb("detected", g)} במצלמה`;
    case "zone_enter":
      return `${obj.label} ${verb("enter", g)} ל${zone || "אזור"}`;
    case "zone_exit":
      return `${obj.label} ${verb("exit", g)} מ${zone || "אזור"}`;
    case "zone_presence":
      return `${obj.label} ${verb("presence", g)} ב${zone || "אזור"}`;
    case "dwell":
      return `${obj.label} ${verb("stay", g)} ב${zone || "אזור"} ${durationShort(state.durationSeconds)}`;
    case "line_cross": {
      const dir = state.direction !== "any" ? ctx.directionLabel?.(state.lineId, state.direction) : null;
      return `${obj.label} ${verb("cross", g)} ${line || "קו"}${dir ? ` — ${dir}` : ""}`;
    }
    case "count": {
      const place = state.countMode === "line" ? line : zone;
      return `ספירת ${obj.plural}${place ? ` — ${place}` : ""}`;
    }
    default:
      return "";
  }
}

export function durationShort(seconds: number): string {
  if (seconds % 3600 === 0 && seconds >= 3600) return seconds === 3600 ? "שעה" : `${seconds / 3600} שעות`;
  if (seconds % 60 === 0 && seconds >= 60) return seconds === 60 ? "דקה" : `${seconds / 60} דקות`;
  return `${seconds} שניות`;
}

export function windowShort(seconds: number): string {
  return durationShort(seconds);
}

export function inferScenarioFromLegacyRule(rule: Rule): string | null {
  const id = rule.conditions.scenario_id;
  if (isSecurityScenarioId(id)) return id;
  return null;
}
