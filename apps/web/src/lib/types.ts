export type FeatureFlags = Record<string, boolean>;

export type HubInfo = {
  name: string;
  version: string;
  environment: string;
  features: FeatureFlags;
  phase?: number;
};

export type User = {
  id: string;
  username: string;
  role: string;
};

export type Camera = {
  id: string;
  name: string;
  location: string | null;
  enabled: boolean;
  status: string;
  created_at: string;
  updated_at: string;
  /** "rtsp" for live network cameras (Phase 3.3). Credentials are never part of the Camera payload. */
  source_type?: "rtsp" | "video_lab" | "other";
  rtsp_url_masked?: string | null;
  has_credentials?: boolean;
  detection_fps?: number | null;
};

/** GET /api/v1/cameras/{id}/live */
export type LiveStatus = {
  camera_id: string;
  enabled: boolean;
  running: boolean;
  connection_state: "disabled" | "connecting" | "online" | "reconnecting" | "offline" | "error";
  received_fps?: number;
  detection_fps_actual?: number;
  detection_fps_target?: number;
  frame_age_sec?: number | null;
  last_frame_unix?: number | null;
  reconnect_count?: number;
  dropped_frames?: { total: number };
  last_error?: { code: string; message_he: string } | null;
  stream?: { width: number; height: number; fps: number | null; codec: string | null } | null;
};

/** POST /api/v1/cameras/rtsp/test */
export type RtspTestResult = {
  ok: boolean;
  code: string | null;
  message_he: string;
  url?: string;
  width?: number;
  height?: number;
  fps?: number | null;
  codec?: string | null;
  latency_ms?: number;
};

/** GET /api/v1/cameras/{id}/ai-test */
export type CameraAiTestStatus = {
  supports_manual_analysis: boolean;
  asset_id: string | null;
  has_rules_or_metrics: boolean;
  active_job: {
    id: string;
    status: string;
    progress?: {
      percent?: number;
      frames_done?: number;
      frames_total?: number;
      phase_he?: string;
    } | null;
    error_he?: string | null;
  } | null;
  latest_job: {
    id: string;
    status: string;
    error_he?: string | null;
    finished_at?: string | null;
  } | null;
  latest_successful_run: {
    id: string;
    analyzed_at: string | null;
    events_total: number;
    analysis_time_seconds: number;
    video_duration_sec: number;
    status: string;
  } | null;
  config_changed_since_last_run: boolean;
};

export type Zone = {
  id: string;
  camera_id: string;
  name: string;
  kind: string;
  points: number[][];
  enabled: boolean;
  created_at: string;
};

export type Line = {
  id: string;
  camera_id: string;
  name: string;
  points: number[][];
  direction: "any" | "a_to_b" | "b_to_a" | string;
  /** Human-readable direction names (e.g. "כניסה" / "יציאה"); optional. */
  label_a_to_b?: string | null;
  label_b_to_a?: string | null;
  enabled: boolean;
  created_at: string;
};

export type RuleAction = { type: "push_notification" | "create_event" };

export type RuleConditions = {
  object_classes: string[];
  /** Optional family filter (PERSON | VEHICLE). Exact classes never expand via family. */
  object_families?: Array<"PERSON" | "VEHICLE"> | null;
  camera_id?: string | null;
  zone_id?: string | null;
  line_id?: string | null;
  direction?: "any" | "a_to_b" | "b_to_a" | string | null;
  trigger?:
    | "zone_presence"
    | "zone_enter"
    | "zone_exit"
    | "line_cross"
    | "dwell"
    | "count_threshold"
    | string
    | null;
  schedule?: { from: string; to: string; days?: number[]; timezone?: string };
  min_duration_seconds?: number;
  count?: number | null;
  threshold?: number | null;
  operator?: "gte" | "gt" | "lte" | "lt" | "eq" | string | null;
  aggregation_window_seconds?: number | null;
  /** Wizard «רק לספור» — each event carries cumulative unique count. */
  running_count?: boolean | null;
  aggregation?: {
    metric?: string;
    window_seconds?: number;
    operator?: string;
    threshold?: number;
    count_on?: string;
  } | null;
  /** Phase 3.3.5C security scenario metadata (additive; ignored by engine matching). */
  scenario_id?: string | null;
  scenario_options?: Record<string, unknown> | null;
  /** Event severity hint stored with the rule (engine reads when present). */
  severity?: "info" | "warning" | "critical" | string | null;
};

export type Rule = {
  id: string;
  name: string;
  enabled: boolean;
  conditions: RuleConditions;
  actions: RuleAction[];
  cooldown_seconds: number;
  last_triggered_at: string | null;
  created_at: string;
  updated_at: string;
};

export type EventItem = {
  id: string;
  camera_id: string;
  rule_id: string | null;
  type: string;
  severity: string;
  object_class: string | null;
  track_id: number | null;
  zone_id: string | null;
  confidence: number | null;
  started_at: string;
  ended_at: string | null;
  state: string;
  message_he: string | null;
  payload: Record<string, unknown>;
  created_at: string;
  media_status?: string;
  trigger_timestamp_sec?: number | null;
  source_analysis_run_id?: string | null;
  has_snapshot?: boolean;
  has_clip?: boolean;
  /** Phase 3.3.5D.1 — concurrency / lifecycle (optional for older payloads). */
  revision?: number;
  assigned_user_id?: string | null;
  first_acknowledged_at?: string | null;
  first_response_at?: string | null;
  resolved_at?: string | null;
  resolved_by_user_id?: string | null;
  resolution_disposition?: string | null;
  resolution_reason?: string | null;
  context?: Record<string, unknown>;
};

export type EventEvidence = {
  event_id: string;
  camera_id: string;
  status: string;
  clip_available?: boolean;
  requested_pre_sec?: number;
  requested_post_sec?: number;
  available_pre_sec?: number | null;
  available_post_sec?: number | null;
  clip_start_at?: string | null;
  clip_end_at?: string | null;
  event_at?: string | null;
  event_marker_sec?: number | null;
  duration_sec?: number | null;
  failure_reason?: string | null;
  reason_code?: string | null;
  context?: Record<string, unknown>;
  legacy?: boolean;
};

export type EventListEnvelope = {
  items: EventItem[];
  next_cursor: string | null;
  has_more: boolean;
};

export type EventCounts = {
  total: number;
  by_state: Record<string, number>;
};

export type EventActivityItem = {
  id: string;
  event_id: string;
  actor_user_id?: string | null;
  actor_username?: string | null;
  actor_origin?: string;
  action: string;
  previous?: Record<string, unknown>;
  new?: Record<string, unknown>;
  metadata?: Record<string, unknown>;
  created_at: string;
};

export type EventListParams = {
  camera_id?: string;
  state?: string;
  severity?: string;
  scenario_id?: string;
  type?: string;
  object_class?: string;
  object_family?: string;
  assigned_user_id?: string;
  disposition?: string;
  created_from?: string;
  created_to?: string;
  exclude_lab?: boolean;
  sort?: "created_at" | "severity";
  limit?: number;
  cursor?: string;
  as_list?: boolean;
};

export type EventResolutionDisposition =
  | "confirmed_security_event"
  | "false_alarm"
  | "authorized_activity"
  | "inconclusive";

// ---- Metrics (mirrors services/edge-api/app/api/metrics_schemas.py) ----

export type MetricScope = "production" | "video_lab";
export type MetricType =
  | "zone_entries"
  | "zone_exits"
  | "line_crossings"
  | "unique_objects"
  | "dwell"
  | "occupancy_peak";
export type MetricBucket = "hour" | "day";
export type MetricBreakdownBy = "camera" | "zone" | "line" | "object_class" | "direction";

export type MetricFilters = {
  scope?: MetricScope;
  analysis_run_id?: string | null;
  from?: string;
  to?: string;
  camera_id?: string;
  zone_id?: string;
  line_id?: string;
  object_class?: string;
  direction?: string;
  window?: string;
};

export type MetricsSummary = {
  scope: MetricScope;
  analysis_run_id: string | null;
  from: string | null;
  to: string | null;
  totals: {
    zone_entries: number;
    zone_exits: number;
    line_crossings: number;
    unique_objects: number;
    events_total: number;
  };
  dwell: { sessions: number; total_seconds: number; avg_seconds: number; max_seconds: number };
  occupancy: {
    camera_id: string;
    zone_id: string;
    current: number;
    peak: number;
    peak_at: string | null;
    updated_at: string | null;
    valid?: boolean;
    last_known?: number | null;
  }[];
  peak_occupancy: number;
  occupancy_avg?: number | null;
  quality?: {
    resolution: string;
    availability: string;
    limitations: string[];
    coverage_ratio: number | null;
  } | null;
  by_class: {
    object_class: string;
    unique_objects: number;
    zone_entries: number;
    zone_exits?: number;
    line_crossings: number;
  }[];
  vehicles: { unique_objects: number; zone_entries: number; zone_exits?: number; line_crossings: number };
  persons: { unique_objects: number; zone_entries: number; zone_exits?: number; line_crossings: number };
};

export type MetricsTimeseries = {
  metric_type: MetricType;
  bucket: MetricBucket;
  points: { bucket_start: string; value: number; count: number }[];
};

export type MetricsBreakdown = {
  metric_type: MetricType;
  by: MetricBreakdownBy;
  items: { key: string; value: number; count: number }[];
};

export type WsMessage =
  | { type: "event.created"; event: EventItem }
  | { type: "event.updated"; event: EventItem }
  | { type: string; event?: EventItem };

export type {
  VideoLabAsset,
  VideoLabJob,
  VideoLabTrackCard,
  VideoLabBestFrame,
  BenchmarkRun,
  BenchmarkHistoryItem,
  TrackReviewStatus,
  AiTestDebugBundle,
  SimulationSession,
  SimulationOverlayFrame,
} from "@/lib/types-video-lab";
