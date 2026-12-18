/**
 * Frontend mirror of VisionLayer product object types.
 * Authoritative backend SSOT: services/edge-api/app/domain/vision_capabilities.py
 * Keep vehicle group and object lists identical — do not invent parallel maps.
 */

export const OBJECT_TYPES = [
  "person",
  "vehicle",
  "car",
  "truck",
  "bus",
  "motorcycle",
  "bicycle",
] as const;

export type VisionObjectType = (typeof OBJECT_TYPES)[number];
export type MetricObjectType = VisionObjectType | "any";

/** Keep in sync with edge-api vision_taxonomy.VEHICLE_CLASSES (includes bicycle). */
export const VEHICLE_CLASSES = ["car", "truck", "bus", "motorcycle", "bicycle"] as const;

export const OBJECT_TYPE_TO_CLASSES: Record<VisionObjectType, readonly string[]> = {
  person: ["person"],
  vehicle: VEHICLE_CLASSES,
  car: ["car"],
  truck: ["truck"],
  bus: ["bus"],
  motorcycle: ["motorcycle"],
  bicycle: ["bicycle"],
};

export const OBJECT_TYPE_LABELS: Record<VisionObjectType, string> = {
  person: "אדם",
  vehicle: "כלי רכב",
  car: "מכונית",
  truck: "משאית",
  bus: "אוטובוס",
  motorcycle: "אופנוע",
  bicycle: "אופניים",
};

export const METRIC_OBJECT_LABELS: Record<MetricObjectType, string> = {
  ...OBJECT_TYPE_LABELS,
  any: "כל האובייקטים",
};

/** Rule Wizard offers only family-level choices; detection still emits detailed classes. */
export const RULE_WIZARD_OBJECT_TYPES = ["person", "vehicle"] as const;
export type RuleWizardObjectType = (typeof RULE_WIZARD_OBJECT_TYPES)[number];

export type MetricDefType =
  | "entries"
  | "exits"
  | "line_crossings"
  | "occupancy_current"
  | "occupancy_peak"
  | "dwell_avg"
  | "dwell_max"
  | "objects_observed"
  | "zone_entries"
  | "zone_exits"
  | "occupancy_avg"
  | "occupancy_above"
  | "camera_objects_current"
  | "dwell_active"
  | "dwell_active_over"
  | "dwell_completed_over"
  | "movement_rate"
  | "activity_by_bucket"
  | "peak_activity_period"
  | "period_comparison"
  | "alerts_total"
  | "alerts_by_severity"
  | "alerts_by_rule";

export type MetricSpatialNeed = "line" | "zone" | "optional_zone" | "camera" | "flexible";

export type MetricTypeConfig = {
  id: MetricDefType;
  label: string;
  description: string;
  spatial: MetricSpatialNeed;
  direction: false | true | "optional";
  realtime?: boolean;
};

export const METRIC_TYPES: MetricTypeConfig[] = [
  {
    id: "entries",
    label: "כניסות",
    description: "כמה אובייקטים נכנסו דרך נקודה מסוימת",
    spatial: "line",
    direction: true,
  },
  {
    id: "exits",
    label: "יציאות",
    description: "כמה אובייקטים יצאו דרך נקודה מסוימת",
    spatial: "line",
    direction: true,
  },
  {
    id: "line_crossings",
    label: "חציות קו",
    description: "כמה אובייקטים חצו קו מסוים",
    spatial: "line",
    direction: "optional",
  },
  {
    id: "occupancy_current",
    label: "כמות כרגע",
    description: "כמה אובייקטים נמצאים עכשיו באזור",
    spatial: "zone",
    direction: false,
    realtime: true,
  },
  {
    id: "occupancy_peak",
    label: "תפוסת שיא",
    description: "הכמות הגבוהה ביותר שנמדדה באזור",
    spatial: "zone",
    direction: false,
  },
  {
    id: "dwell_avg",
    label: "זמן שהייה ממוצע",
    description: "כמה זמן בממוצע אובייקטים שוהים באזור",
    spatial: "zone",
    direction: false,
  },
  {
    id: "dwell_max",
    label: "זמן שהייה מקסימלי",
    description: "השהייה הארוכה ביותר שנמדדה באזור",
    spatial: "zone",
    direction: false,
  },
  {
    id: "objects_observed",
    label: "אובייקטים שנצפו",
    description: "כמה מסלולי מעקב נצפו במצלמה או באזור",
    spatial: "optional_zone",
    direction: false,
  },
  {
    id: "zone_entries",
    label: "כניסות לאזור",
    description: "כניסות מאושרות מבחוץ אל תוך האזור",
    spatial: "zone",
    direction: false,
  },
  {
    id: "zone_exits",
    label: "יציאות מאזור",
    description: "יציאות מאושרות מהאזור",
    spatial: "zone",
    direction: false,
  },
  {
    id: "occupancy_avg",
    label: "תפוסה ממוצעת",
    description: "ממוצע תפוסה לפי משך הזמן של כל ערך",
    spatial: "zone",
    direction: false,
  },
  {
    id: "dwell_completed_over",
    label: "שהיות מעל סף",
    description: "שהיות שהושלמו ונמשכו יותר מהסף",
    spatial: "zone",
    direction: false,
  },
  {
    id: "movement_rate",
    label: "קצב תנועה לשעה",
    description: "חציות קו ביחס למשך החלון",
    spatial: "line",
    direction: "optional",
  },
  {
    id: "alerts_total",
    label: "סך התראות",
    description: "התראות תפעוליות בחלון שנבחר",
    spatial: "optional_zone",
    direction: false,
  },
  {
    id: "camera_objects_current",
    label: "אובייקטים כרגע במצלמה",
    description: "כמה אובייקטים נמצאים כרגע בשדה הראייה",
    spatial: "camera",
    direction: false,
    realtime: true,
  },
  {
    id: "occupancy_above",
    label: "משך מעל סף תפוסה",
    description: "כמה זמן התפוסה באזור הייתה מעל הסף",
    spatial: "zone",
    direction: false,
  },
  {
    id: "dwell_active",
    label: "שהייה פעילה",
    description: "משך השהייה של אובייקטים שעדיין באזור",
    spatial: "zone",
    direction: false,
    realtime: true,
  },
  {
    id: "dwell_active_over",
    label: "שוהים כרגע מעל סף",
    description: "כמה שוהים עכשיו באזור יותר מהסף",
    spatial: "zone",
    direction: false,
    realtime: true,
  },
  {
    id: "activity_by_bucket",
    label: "פעילות לאורך זמן",
    description: "ספירה לפי דקה או שעה",
    spatial: "flexible",
    direction: "optional",
  },
  {
    id: "peak_activity_period",
    label: "תקופת שיא פעילות",
    description: "הדלי עם הספירה הגבוהה ביותר בחלון",
    spatial: "flexible",
    direction: "optional",
  },
  {
    id: "period_comparison",
    label: "השוואה לתקופה קודמת",
    description: "שינוי מול חלון קודם באותו אורך",
    spatial: "flexible",
    direction: "optional",
  },
  {
    id: "alerts_by_severity",
    label: "התראות לפי חומרה",
    description: "פילוח התראות תפעוליות לפי חומרה",
    spatial: "optional_zone",
    direction: false,
  },
  {
    id: "alerts_by_rule",
    label: "התראות לפי חוק",
    description: "פילוח התראות תפעוליות לפי חוק",
    spatial: "optional_zone",
    direction: false,
  },
];

export type VisionCapabilities = {
  objectTypes: typeof OBJECT_TYPES;
  metricTypes: typeof METRIC_TYPES;
  supportsZones: true;
  supportsLines: true;
  supportsDirection: true;
  supportsTracking: true;
  vehicleClasses: typeof VEHICLE_CLASSES;
};

export const VISION_CAPABILITIES: VisionCapabilities = {
  objectTypes: OBJECT_TYPES,
  metricTypes: METRIC_TYPES,
  supportsZones: true,
  supportsLines: true,
  supportsDirection: true,
  supportsTracking: true,
  vehicleClasses: VEHICLE_CLASSES,
};

export function resolveObjectClasses(objectType: VisionObjectType): string[] {
  return [...OBJECT_TYPE_TO_CLASSES[objectType]];
}

export function metricTypeConfig(id: MetricDefType): MetricTypeConfig {
  const found = METRIC_TYPES.find((m) => m.id === id);
  if (!found) throw new Error(`unknown metric type: ${id}`);
  return found;
}
