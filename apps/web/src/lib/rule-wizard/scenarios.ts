/**
 * Security scenario catalog for Phase 3.3.5C.
 * Presets map onto existing rule-engine triggers without changing execution semantics.
 *
 * Create-flow offers SECURITY_SCENARIOS only. Legacy ids (e.g. vehicle_passage_dwell)
 * remain resolvable for editing existing rules without losing metadata.
 */
import type { WizardDirection } from "@/lib/rule-wizard/types";

export const SECURITY_SCENARIO_IDS = [
  "restricted_area_intrusion",
  "boundary_crossing",
  "extended_presence",
  "after_hours_activity",
  "object_presence",
  /** @deprecated Merged into extended_presence — kept for editing saved rules. */
  "vehicle_passage_dwell",
] as const;

export type SecurityScenarioId = (typeof SECURITY_SCENARIO_IDS)[number];

export type IntrusionEntryMode = "outside_to_inside" | "confirmed_presence";

export type ScenarioGeometryKind = "zone" | "line" | "zone_or_full_frame";

export type ScenarioDef = {
  id: SecurityScenarioId;
  labelHe: string;
  descriptionHe: string;
  geometry: ScenarioGeometryKind;
  /** Allowed object selection modes for this scenario. */
  objects: "any" | "vehicle_only";
  /** Show dwell duration field. */
  requiresDuration: boolean;
  /** Show direction (line). */
  requiresDirection: boolean;
  /** Show intrusion entry-mode choice. */
  requiresEntryMode: boolean;
  /** After-hours: schedule is the alarm-active window (required custom). */
  requiresAlarmSchedule: boolean;
  defaultDurationSeconds: number;
  defaultDirection: WizardDirection;
  defaultEntryMode: IntrusionEntryMode;
  defaultSeverity: "info" | "warning" | "critical";
  /** Cooldown applies only when the mapped trigger is not exempt. */
  defaultCooldownSeconds: number;
  icon: "ShieldAlert" | "ArrowLeftRight" | "Timer" | "Moon" | "Car" | "ScanEye";
};

/** Scenarios offered when creating a new security rule. */
export const SECURITY_SCENARIOS: ScenarioDef[] = [
  {
    id: "restricted_area_intrusion",
    labelHe: "חדירה לאזור מוגבל",
    descriptionHe: "התראה כאשר אדם או רכב נכנסים לאזור מוגבל, או כשנוכחות מאושרת באזור.",
    geometry: "zone",
    objects: "any",
    requiresDuration: false,
    requiresDirection: false,
    requiresEntryMode: true,
    requiresAlarmSchedule: false,
    defaultDurationSeconds: 30,
    defaultDirection: "any",
    defaultEntryMode: "outside_to_inside",
    defaultSeverity: "critical",
    defaultCooldownSeconds: 30,
    icon: "ShieldAlert",
  },
  {
    id: "boundary_crossing",
    labelHe: "חציית גבול",
    descriptionHe: "התראה כאשר אובייקט חוצה קו גבול סופי — בכיוון אחד או בשני הכיוונים.",
    geometry: "line",
    objects: "any",
    requiresDuration: false,
    requiresDirection: true,
    requiresEntryMode: false,
    requiresAlarmSchedule: false,
    defaultDurationSeconds: 30,
    defaultDirection: "any",
    defaultEntryMode: "outside_to_inside",
    defaultSeverity: "warning",
    defaultCooldownSeconds: 0,
    icon: "ArrowLeftRight",
  },
  {
    id: "extended_presence",
    labelHe: "שהייה חריגה",
    descriptionHe:
      "התראה כאשר אדם או רכב נשארים באזור מעבר לזמן שהוגדר. מתאים גם לאזור מעבר — אינו מזהה חסימה פיזית.",
    geometry: "zone",
    objects: "any",
    requiresDuration: true,
    requiresDirection: false,
    requiresEntryMode: false,
    requiresAlarmSchedule: false,
    defaultDurationSeconds: 60,
    defaultDirection: "any",
    defaultEntryMode: "outside_to_inside",
    defaultSeverity: "warning",
    defaultCooldownSeconds: 60,
    icon: "Timer",
  },
  {
    id: "after_hours_activity",
    labelHe: "פעילות מחוץ לשעות המותרות",
    descriptionHe: "התראה על נוכחות מאושרת בשעות שבהן ההתראה פעילה (כולל חציית חצות).",
    geometry: "zone_or_full_frame",
    objects: "any",
    requiresDuration: false,
    requiresDirection: false,
    requiresEntryMode: false,
    requiresAlarmSchedule: true,
    defaultDurationSeconds: 30,
    defaultDirection: "any",
    defaultEntryMode: "confirmed_presence",
    defaultSeverity: "critical",
    defaultCooldownSeconds: 60,
    icon: "Moon",
  },
  {
    id: "object_presence",
    labelHe: "זיהוי אובייקט",
    descriptionHe: "התראה על נוכחות מאושרת של אובייקט בשדה הראייה או באזור שנבחר.",
    geometry: "zone_or_full_frame",
    objects: "any",
    requiresDuration: false,
    requiresDirection: false,
    requiresEntryMode: false,
    requiresAlarmSchedule: false,
    defaultDurationSeconds: 30,
    defaultDirection: "any",
    defaultEntryMode: "confirmed_presence",
    defaultSeverity: "info",
    defaultCooldownSeconds: 30,
    icon: "ScanEye",
  },
];

/** Legacy create-catalog entry kept only for editing saved rules. */
const LEGACY_SCENARIOS: ScenarioDef[] = [
  {
    id: "vehicle_passage_dwell",
    labelHe: "שהיית רכב באזור מעבר",
    descriptionHe: "התראה כאשר רכב שוהה באזור מעבר מעבר לזמן שהוגדר. אינה מזהה חסימה פיזית.",
    geometry: "zone",
    objects: "vehicle_only",
    requiresDuration: true,
    requiresDirection: false,
    requiresEntryMode: false,
    requiresAlarmSchedule: false,
    defaultDurationSeconds: 30,
    defaultDirection: "any",
    defaultEntryMode: "outside_to_inside",
    defaultSeverity: "warning",
    defaultCooldownSeconds: 60,
    icon: "Car",
  },
];

export const SCENARIO_BY_ID: Record<SecurityScenarioId, ScenarioDef> = Object.fromEntries(
  [...SECURITY_SCENARIOS, ...LEGACY_SCENARIOS].map((s) => [s.id, s]),
) as Record<SecurityScenarioId, ScenarioDef>;

export function isSecurityScenarioId(value: unknown): value is SecurityScenarioId {
  return typeof value === "string" && (SECURITY_SCENARIO_IDS as readonly string[]).includes(value);
}

/** Triggers that bypass per-rule cooldown in the engine. */
export const COOLDOWN_EXEMPT_TRIGGERS = new Set(["zone_enter", "zone_exit", "line_cross"]);

export function scenarioMapsToTrigger(
  scenarioId: SecurityScenarioId,
  opts: { entryMode?: IntrusionEntryMode },
): "zone_enter" | "zone_presence" | "dwell" | "line_cross" {
  switch (scenarioId) {
    case "restricted_area_intrusion":
      return opts.entryMode === "confirmed_presence" ? "zone_presence" : "zone_enter";
    case "boundary_crossing":
      return "line_cross";
    case "extended_presence":
    case "vehicle_passage_dwell":
      return "dwell";
    case "after_hours_activity":
    case "object_presence":
      return "zone_presence";
    default:
      return "zone_presence";
  }
}

export function scenarioLabelHe(id: string | null | undefined): string | null {
  if (!id || !isSecurityScenarioId(id)) return null;
  // Unified product label for the merged dwell scenario (including legacy id).
  if (id === "vehicle_passage_dwell") return SCENARIO_BY_ID.extended_presence.labelHe;
  return SCENARIO_BY_ID[id].labelHe;
}
