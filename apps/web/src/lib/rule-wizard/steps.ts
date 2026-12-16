/**
 * Dynamic step list + validation — Phase 3.3.5C security scenario flow.
 */
import { ACTION_BY_ID, spatialRequirement } from "@/lib/rule-wizard/config";
import { COOLDOWN_EXEMPT_TRIGGERS, SCENARIO_BY_ID, scenarioMapsToTrigger } from "@/lib/rule-wizard/scenarios";
import type { RuleWizardState, StepGroup, StepId } from "@/lib/rule-wizard/types";

export const STEP_GROUPS: { id: StepGroup; label: string }[] = [
  { id: "scenario", label: "תרחיש" },
  { id: "object", label: "אובייקט" },
  { id: "place", label: "מקום" },
  { id: "when", label: "תנאים" },
  { id: "review", label: "סיכום ובדיקה" },
  // Legacy / rare
  { id: "camera", label: "מצלמה" },
  { id: "happens", label: "מה קורה" },
];

export const STEP_GROUP_OF: Record<StepId, StepGroup> = {
  camera: "camera",
  scenario: "scenario",
  object: "object",
  action: "happens",
  count_mode: "happens",
  place: "place",
  details: "place",
  conditions: "when",
  review: "review",
};

export function isSecurityFlow(state: RuleWizardState): boolean {
  return state.scenarioId != null || (!state.action && !state.legacy?.legacyAction);
}

export function detailsNeeded(state: RuleWizardState): boolean {
  if (state.scenarioId) {
    const sc = SCENARIO_BY_ID[state.scenarioId];
    return sc.requiresDuration;
  }
  if (!state.action) return false;
  const req = ACTION_BY_ID[state.action]?.requires;
  if (!req) return false;
  if (req.duration || req.direction) return true;
  if (state.action === "count") return true;
  if (state.legacy?.presenceDurationSeconds) return true;
  return false;
}

/**
 * Ordered steps.
 * Production create with locked camera: scenario → object → place → [details] → conditions → review
 * Never shows camera when cameraLocked or cameraId already set for create.
 */
export function computeSteps(state: RuleWizardState): StepId[] {
  const steps: StepId[] = [];

  // Camera step only for unlocked create without camera (should not happen in production).
  if (!state.cameraId && !state.cameraLocked) {
    steps.push("camera");
  }

  if (state.scenarioId || !state.action) {
    // Security scenario flow (default for new rules).
    steps.push("scenario", "object", "place");
    if (detailsNeeded(state)) steps.push("details");
    steps.push("conditions", "review");
    return steps;
  }

  // Legacy edit path (action-based, e.g. count rules without scenario_id).
  steps.push("object", "action");
  if (state.action === "count") steps.push("count_mode");
  const spatial = spatialRequirement(state.action, state.countMode);
  if (spatial || state.action === "detected") steps.push("place");
  if (detailsNeeded(state)) steps.push("details");
  steps.push("conditions", "review");
  return steps;
}

function hasObjectFilter(state: RuleWizardState): boolean {
  if (state.objectMode === "detailed") {
    return state.objectClasses.length > 0 || Boolean(state.legacy?.objectClasses?.length);
  }
  return state.objectFamilies.length > 0 || state.object != null || Boolean(state.legacy?.objectClasses?.length);
}

export function stepError(state: RuleWizardState, step: StepId): string | null {
  switch (step) {
    case "camera":
      return state.cameraId ? null : "יש לבחור מצלמה כדי להמשיך.";
    case "scenario":
      return state.scenarioId ? null : "בחרו תרחיש אבטחה כדי להמשיך.";
    case "object":
      return hasObjectFilter(state) ? null : "בחרו מה לזהות.";
    case "action":
      return state.action ? null : "בחרו מה צריך לקרות.";
    case "count_mode":
      return state.countMode ? null : "בחרו איפה לספור.";
    case "place": {
      if (state.scenarioId) {
        const sc = SCENARIO_BY_ID[state.scenarioId];
        if (sc.geometry === "line") {
          if (!state.lineId) return "סמנו קו, בחרו כיוון מעבר, ולחצו «שמור והמשך».";
          if (state.direction !== "any" && state.direction !== "a_to_b" && state.direction !== "b_to_a") {
            return "בחרו כיוון מעבר על התמונה.";
          }
          return null;
        }
        if (sc.geometry === "zone_or_full_frame") {
          if (state.useFullFrame) return null;
          if (!state.zoneId) return "בחרו אזור או את כל שדה הראייה.";
          return null;
        }
        // zone required
        if (!state.zoneId) return "יש לבחור אזור כדי להמשיך.";
        return null;
      }
      if (state.action === "detected") return null;
      const need = spatialRequirement(state.action, state.countMode);
      if (need === "zone" && !state.zoneId) return "יש לבחור אזור כדי להמשיך.";
      if (need === "line" && !state.lineId) {
        return "סמנו קו, בחרו כיוון מעבר, ולחצו «שמור והמשך».";
      }
      if (need === "line" && state.lineId && state.direction !== "any" && state.direction !== "a_to_b" && state.direction !== "b_to_a") {
        return "בחרו כיוון מעבר על התמונה.";
      }
      return null;
    }
    case "details": {
      if (state.scenarioId && SCENARIO_BY_ID[state.scenarioId].requiresDuration) {
        if (!(state.durationSeconds > 0)) return "יש להזין זמן שהייה גדול מאפס.";
        return null;
      }
      if (state.action === "dwell" && !(state.durationSeconds > 0)) return "יש להזין זמן שהייה גדול מאפס.";
      if (state.action === "count" && state.countThresholdEnabled) {
        if (!(state.countThreshold >= 1)) return "יש להזין כמות של לפחות 1.";
        if (!(state.countWindowSeconds >= 60)) return "פרק הזמן חייב להיות לפחות דקה.";
      }
      return null;
    }
    case "conditions": {
      if (state.scenarioId && SCENARIO_BY_ID[state.scenarioId].requiresAlarmSchedule) {
        if (state.schedule.mode !== "custom") {
          return "יש להגדיר את שעות פעילות ההתראה (כולל אפשרות לחציית חצות).";
        }
      }
      if (state.schedule.mode === "custom") {
        const { from, to, days } = state.schedule;
        if (!/^\d{2}:\d{2}$/.test(from) || !/^\d{2}:\d{2}$/.test(to)) return "יש להזין שעות תקינות.";
        if (days !== null && days.length === 0) return "יש לבחור לפחות יום אחד.";
      }
      return null;
    }
    default:
      return null;
  }
}

export function firstIncompleteStep(state: RuleWizardState): StepId | null {
  for (const step of computeSteps(state)) {
    if (step === "review") continue;
    if (stepError(state, step)) return step;
  }
  return null;
}

/** Whether the UI should show the cooldown control for the current mapping. */
export function cooldownAppliesToState(state: RuleWizardState): boolean {
  if (state.scenarioId) {
    const trigger = scenarioMapsToTrigger(state.scenarioId, { entryMode: state.entryMode });
    return !COOLDOWN_EXEMPT_TRIGGERS.has(trigger);
  }
  if (state.action === "zone_enter" || state.action === "zone_exit" || state.action === "line_cross") {
    return false;
  }
  if (state.action === "count" && !state.countThresholdEnabled) {
    // running_count on enter/exit/cross — exempt for those triggers
    return false;
  }
  return true;
}
