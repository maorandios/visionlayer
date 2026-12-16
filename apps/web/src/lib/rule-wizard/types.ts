/**
 * Rule Wizard domain types — Phase 3.3.5C security-scenario flow.
 *
 * The wizard never exposes raw engine trigger ids to the user for new rules.
 * Legacy rules may still surface notes for unsupported fields.
 */

import type { IntrusionEntryMode, SecurityScenarioId } from "@/lib/rule-wizard/scenarios";

/** @deprecated Prefer SecurityScenarioId for new rules; kept for legacy convert. */
export type WizardActionId =
  | "detected"
  | "zone_enter"
  | "zone_exit"
  | "zone_presence"
  | "dwell"
  | "line_cross"
  | "count";

export type WizardObjectId =
  | "person"
  | "vehicle"
  | "both"
  | "car"
  | "truck"
  | "motorcycle"
  | "bicycle"
  | "bus";

export type ObjectSelectMode = "family" | "detailed";

export type CountMode = "zone" | "zone_exit" | "line";

export type WizardDirection = "any" | "a_to_b" | "b_to_a";

export type WizardSchedule =
  | { mode: "always" }
  | { mode: "custom"; from: string; to: string; days: number[] | null };

export type WizardSeverity = "info" | "warning" | "critical";

export type WizardOutcome = {
  createEvent: true;
  /** Legacy-only; new Rules never set this from the UI. */
  notify: boolean;
};

export type LegacyInfo = {
  notes: string[];
  objectClasses: string[] | null;
  countOperator: "gte" | "gt" | "lte" | "lt" | "eq" | null;
  presenceDurationSeconds: number | null;
  /** Legacy action/count flow when no scenario_id. */
  legacyAction: WizardActionId | null;
};

export type RuleWizardState = {
  cameraId: string | null;
  /** Immutable once set for production create (camera-centric). */
  cameraLocked: boolean;
  scenarioId: SecurityScenarioId | null;
  entryMode: IntrusionEntryMode;
  objectMode: ObjectSelectMode;
  /** Family selection when objectMode=family. */
  objectFamilies: Array<"PERSON" | "VEHICLE">;
  /** Detailed classes when objectMode=detailed. */
  objectClasses: string[];
  /** Legacy single-object shortcut (edit/compat). */
  object: WizardObjectId | null;
  /** Legacy action when editing rules without scenario. */
  action: WizardActionId | null;
  zoneId: string | null;
  lineId: string | null;
  /** Full-frame presence (object_presence / after_hours). */
  useFullFrame: boolean;
  direction: WizardDirection;
  durationSeconds: number;
  countMode: CountMode | null;
  countThresholdEnabled: boolean;
  countThreshold: number;
  countWindowSeconds: number;
  schedule: WizardSchedule;
  severity: WizardSeverity;
  outcome: WizardOutcome;
  name: string;
  enabled: boolean;
  cooldownSeconds: number;
  /** Geometry ids created during this wizard session (cleanup on cancel). */
  sessionCreatedZoneIds: string[];
  sessionCreatedLineIds: string[];
  /** Test completed with at least one confirmed match. */
  testVerified: boolean;
  legacy: LegacyInfo | null;
};

/**
 * Production security flow:
 *   scenario → object → place → conditions → review
 * Legacy edit without scenario may still use action/count_mode/details.
 */
export type StepId =
  | "camera"
  | "scenario"
  | "object"
  | "action"
  | "count_mode"
  | "place"
  | "details"
  | "conditions"
  | "review";

export type StepGroup = "scenario" | "object" | "place" | "when" | "review" | "camera" | "happens";

export const DEFAULT_WIZARD_STATE: RuleWizardState = {
  cameraId: null,
  cameraLocked: false,
  scenarioId: null,
  entryMode: "outside_to_inside",
  objectMode: "family",
  objectFamilies: ["PERSON"],
  objectClasses: [],
  object: null,
  action: null,
  zoneId: null,
  lineId: null,
  useFullFrame: false,
  direction: "any",
  durationSeconds: 30,
  countMode: null,
  countThresholdEnabled: true,
  countThreshold: 5,
  countWindowSeconds: 600,
  schedule: { mode: "always" },
  severity: "warning",
  outcome: { createEvent: true, notify: false },
  name: "",
  enabled: true,
  cooldownSeconds: 30,
  sessionCreatedZoneIds: [],
  sessionCreatedLineIds: [],
  testVerified: false,
  legacy: null,
};
