const OBJECT_HE: Record<string, string> = {
  person: "אדם",
  car: "רכב",
  truck: "משאית",
  bus: "אוטובוס",
  bicycle: "אופניים",
  motorcycle: "אופנוע",
  dog: "כלב",
  cat: "חתול",
};

const SEVERITY_HE: Record<string, string> = {
  info: "נמוכה",
  warning: "בינונית",
  critical: "קריטית",
};

const STATE_HE: Record<string, string> = {
  new: "חדש",
  in_progress: "בטיפול",
  acknowledged: "אושר (מסמך ישן)",
  resolved: "סגור",
};

export function objectClassHe(value: string | null | undefined): string {
  if (!value) return "—";
  return OBJECT_HE[value] ?? value;
}

export function severityHe(value: string | null | undefined): string {
  if (!value) return "—";
  return SEVERITY_HE[value] ?? value;
}

export function stateHe(value: string | null | undefined): string {
  if (!value) return "—";
  return STATE_HE[value] ?? value;
}

export function formatDateTime(iso: string): string {
  try {
    return new Intl.DateTimeFormat("he-IL", {
      dateStyle: "short",
      timeStyle: "short",
    }).format(new Date(iso));
  } catch {
    return iso;
  }
}

export function isToday(iso: string): boolean {
  const d = new Date(iso);
  const now = new Date();
  return (
    d.getFullYear() === now.getFullYear() &&
    d.getMonth() === now.getMonth() &&
    d.getDate() === now.getDate()
  );
}

export function cameraStatusHe(status: string): string {
  if (status === "online") return "מחוברת";
  if (status === "offline") return "מנותקת";
  return "לא ידוע";
}

/** Operator-facing scenario / confirmation labels — never show raw identifiers. */
const SCENARIO_HE: Record<string, string> = {
  perimeter_intrusion: "חדירה להיקף",
  boundary_crossing: "חציית גבול",
  extended_presence: "שהייה חריגה",
  after_hours_activity: "פעילות מחוץ לשעות המותרות",
  crowd_threshold: "סף התקהלות",
  vehicle_in_restricted_zone: "רכב באזור אסור",
  object_left_behind: "חפץ שנשאר",
};

const CONFIRM_REASON_HE: Record<string, string> = {
  finite_segment_intersection: "חציית קו מאומתת",
  ray_cast_crossing: "חציית קו (קרן)",
  zone_entry: "כניסה לאזור",
  zone_exit: "יציאה מאזור",
  zone_presence: "נוכחות באזור",
  dwell_exceeded: "חריגת זמן שהייה",
  count_threshold: "חריגת סף ספירה",
};

export function scenarioIdHe(value: string | null | undefined): string | null {
  if (!value) return null;
  return SCENARIO_HE[value] ?? null;
}

export function confirmReasonHe(value: string | null | undefined): string | null {
  if (!value) return null;
  return CONFIRM_REASON_HE[value] ?? null;
}

/** Prefer Hebrew label; fall back to mapped id; never return opaque snake_case when mapped. */
export function operatorLabelHe(
  raw: string | null | undefined,
  map: (v: string | null | undefined) => string | null,
): string | null {
  if (!raw) return null;
  if (/[\u0590-\u05FF]/.test(raw)) return raw;
  return map(raw) ?? raw;
}
