import type { MetricDefType, MetricObjectType, VisionObjectType } from "@/lib/vision-capabilities";

export type MetricScopeType = "camera" | "zone" | "line";
export type MetricDirection = "any" | "a_to_b" | "b_to_a";

export type MetricWizardStep =
  | "type"
  | "object"
  | "place"
  | "summary"
  | "draw-zone";

export type MetricWizardState = {
  metricType: MetricDefType | null;
  objectType: VisionObjectType | null;
  scopeType: MetricScopeType;
  zoneId: string | null;
  lineId: string | null;
  direction: MetricDirection | null;
  name: string;
};

export const DEFAULT_METRIC_WIZARD: MetricWizardState = {
  metricType: null,
  objectType: null,
  scopeType: "camera",
  zoneId: null,
  lineId: null,
  direction: null,
  name: "",
};

export type MetricDefinition = {
  id: string;
  camera_id: string;
  name: string;
  metric_type: MetricDefType;
  object_type: MetricObjectType;
  object_classes: string[];
  scope_type: MetricScopeType;
  zone_id: string | null;
  line_id: string | null;
  direction: MetricDirection | null;
  enabled: boolean;
  created_at: string;
  updated_at: string;
  engine_metric_type?: string | null;
  value_field?: string | null;
  params?: Record<string, unknown>;
  display_order?: number;
  geometry_revision?: number | null;
};

export type MetricReading = {
  definition_id?: string;
  name?: string;
  metric_type: string;
  unit: string;
  window: string;
  window_kind?: string;
  value: number | null;
  availability: string;
  partial: boolean;
  limitations: string[];
  series: Array<{ t: string; value: number | null }>;
  breakdown: Array<{ key: string; value: number }>;
  stats: Record<string, number | string | null>;
  comparison: { previous: number | null; change_ratio: number | null; reason: string | null };
  coverage_seconds?: number | null;
  coverage_ratio?: number | null;
  resolution?: string | null;
  geometry?: { camera_id: string; zone_id: string | null; line_id: string | null };
  params?: Record<string, unknown>;
  object_type?: string;
};
