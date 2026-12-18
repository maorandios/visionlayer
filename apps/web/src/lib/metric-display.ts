import type { MetricReading } from "@/lib/metric-wizard/types";

export const WINDOW_LABELS: Record<string, string> = {
  last_5m: "5 דקות",
  last_15m: "15 דקות",
  last_30m: "30 דקות",
  last_1h: "שעה",
  last_24h: "24 שעות",
  today: "היום",
  yesterday: "אתמול",
  last_7d: "7 ימים",
  last_30d: "30 ימים",
  "15m": "15 דקות",
  "1h": "שעה",
  "24h": "24 שעות",
};

export function windowToPreset(windowId: string): string {
  if (windowId === "15m") return "last_15m";
  if (windowId === "1h") return "last_1h";
  if (windowId === "24h") return "last_24h";
  return windowId;
}

export function formatMetricValue(reading: MetricReading | null | undefined): string {
  if (!reading || reading.value == null) return "—";
  if (reading.unit === "seconds") {
    const seconds = reading.value;
    if (seconds < 60) return `${Math.round(seconds)} שנ׳`;
    const minutes = Math.floor(seconds / 60);
    const rest = Math.round(seconds % 60);
    return rest ? `${minutes} דק׳ ${rest} שנ׳` : `${minutes} דק׳`;
  }
  if (reading.unit === "percent") return `${reading.value}%`;
  if (reading.unit === "per_hour") return `${reading.value}`;
  if (Number.isInteger(reading.value)) return String(reading.value);
  return reading.value.toFixed(1);
}

export function unitLabel(unit: string): string {
  if (unit === "seconds") return "משך";
  if (unit === "percent") return "שינוי";
  if (unit === "per_hour") return "לשעה";
  if (unit === "tracks") return "מסלולים";
  return "";
}

export function availabilityLabel(reading: MetricReading | null | undefined): string {
  if (!reading) return "אין נתון";
  if (reading.availability === "live") return "חי";
  if (reading.availability === "stale") return "לא עדכני";
  if (reading.availability === "partial_coverage") return "כיסוי חלקי";
  if (reading.availability === "insufficient_data" || reading.value == null) return "אין נתון";
  if (reading.availability === "unavailable") return "לא זמין";
  return "מעודכן";
}

export function chartKind(metricType: string): "line" | "bar" | "duration" | "breakdown" {
  if (metricType.startsWith("alerts_by")) return "breakdown";
  if (metricType.startsWith("dwell") || metricType === "occupancy_above") return "duration";
  if (metricType.startsWith("occupancy") || metricType === "movement_rate" || metricType === "camera_objects_current") return "line";
  return "bar";
}
