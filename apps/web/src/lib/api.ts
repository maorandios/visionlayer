import type {
  Camera,
  EventActivityItem,
  EventCounts,
  EventEvidence,
  EventItem,
  EventListEnvelope,
  EventListParams,
  EventResolutionDisposition,
  HubInfo,
  Line,
  LiveStatus,
  RtspTestResult,
  MetricBreakdownBy,
  MetricBucket,
  MetricFilters,
  MetricType,
  MetricsBreakdown,
  MetricsSummary,
  MetricsTimeseries,
  Rule,
  User,
  Zone,
} from "@/lib/types";
import type { MetricDefinition } from "@/lib/metric-wizard/types";

const API_BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public code?: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

async function parseError(res: Response): Promise<ApiError> {
  try {
    const body = await res.json();
    const msg = body?.error?.message ?? "לא הצלחנו לטעון את הנתונים";
    const code = body?.error?.code;
    return new ApiError(msg, res.status, code);
  } catch {
    return new ApiError("לא הצלחנו לטעון את הנתונים", res.status);
  }
}

async function request<T>(
  path: string,
  options: RequestInit = {},
  token?: string | null,
): Promise<T> {
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
  };
  if (options.headers) {
    Object.assign(headers, options.headers as Record<string, string>);
  }
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  const res = await fetch(`${API_BASE}${path}`, { ...options, headers });
  if (!res.ok) {
    throw await parseError(res);
  }
  if (res.status === 204) {
    return undefined as T;
  }
  return res.json() as Promise<T>;
}

function metricQuery(filters: MetricFilters, extra: Record<string, string> = {}): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries({ ...filters, ...extra })) {
    if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  }
  const s = q.toString();
  return s ? `?${s}` : "";
}

function eventListQuery(params: EventListParams = {}): string {
  const q = new URLSearchParams();
  const entries: Array<[string, string | number | boolean | undefined | null]> = [
    ["camera_id", params.camera_id],
    ["state", params.state],
    ["severity", params.severity],
    ["scenario_id", params.scenario_id],
    ["type", params.type],
    ["object_class", params.object_class],
    ["object_family", params.object_family],
    ["assigned_user_id", params.assigned_user_id],
    ["disposition", params.disposition],
    ["created_from", params.created_from],
    ["created_to", params.created_to],
    ["exclude_lab", params.exclude_lab ? "true" : undefined],
    ["sort", params.sort],
    ["limit", params.limit],
    ["cursor", params.cursor],
    ["as_list", params.as_list === false ? "false" : params.as_list === true ? "true" : undefined],
  ];
  for (const [key, value] of entries) {
    if (value !== undefined && value !== null && value !== "") q.set(key, String(value));
  }
  const s = q.toString();
  return s ? `?${s}` : "";
}

export const api = {
  baseUrl: API_BASE,
  wsEventsUrl(token: string) {
    const http = new URL(API_BASE);
    http.protocol = http.protocol === "https:" ? "wss:" : "ws:";
    http.pathname = "/ws/events";
    http.search = "";
    http.searchParams.set("token", token);
    return http.toString();
  },

  hub(): Promise<HubInfo> {
    return request<HubInfo>("/");
  },

  health() {
    return request<{ status: string; service?: string; version?: string }>("/health");
  },

  ready() {
    return request<{ status: string; checks?: { database?: boolean } }>("/ready");
  },

  login(username: string, password: string) {
    return request<{ access_token: string; token_type: string }>(
      "/api/v1/auth/login",
      { method: "POST", body: JSON.stringify({ username, password }) },
    );
  },

  logout(token: string) {
    return request("/api/v1/auth/logout", { method: "POST" }, token);
  },

  me(token: string) {
    return request<User>("/api/v1/auth/me", {}, token);
  },

  users: {
    list(token: string) {
      return request<User[]>("/api/v1/auth/users", {}, token);
    },
  },

  cameras: {
    list(token: string) {
      return request<Camera[]>("/api/v1/cameras", {}, token);
    },
    get(token: string, id: string) {
      return request<Camera>(`/api/v1/cameras/${id}`, {}, token);
    },
    async snapshotBlob(token: string, id: string) {
      const res = await fetch(`${API_BASE}/api/v1/cameras/${id}/snapshot`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw await parseError(res);
      return res.blob();
    },
    create(
      token: string,
      body: Partial<Camera> & {
        name: string;
        location?: string | null;
        rtsp_url?: string;
        rtsp_username?: string;
        rtsp_password?: string;
      },
    ) {
      return request<Camera>(
        "/api/v1/cameras",
        { method: "POST", body: JSON.stringify(body) },
        token,
      );
    },
    update(token: string, id: string, body: Record<string, unknown>) {
      return request<Camera>(
        `/api/v1/cameras/${id}`,
        { method: "PATCH", body: JSON.stringify(body) },
        token,
      );
    },
    delete(token: string, id: string) {
      return request<void>(`/api/v1/cameras/${id}`, { method: "DELETE" }, token);
    },
    enable(token: string, id: string) {
      return request<Camera>(`/api/v1/cameras/${id}/enable`, { method: "POST" }, token);
    },
    disable(token: string, id: string) {
      return request<Camera>(`/api/v1/cameras/${id}/disable`, { method: "POST" }, token);
    },
    rtspTest(
      token: string,
      body: { rtsp_url?: string; rtsp_username?: string; rtsp_password?: string; camera_id?: string },
    ) {
      return request<RtspTestResult>(
        "/api/v1/cameras/rtsp/test",
        { method: "POST", body: JSON.stringify(body) },
        token,
      );
    },
    liveStatus(token: string, id: string) {
      return request<LiveStatus>(`/api/v1/cameras/${id}/live`, {}, token);
    },
    liveStart(token: string, id: string) {
      return request<{ running: boolean }>(`/api/v1/cameras/${id}/live/start`, { method: "POST" }, token);
    },
    liveStop(token: string, id: string) {
      return request<{ running: boolean }>(`/api/v1/cameras/${id}/live/stop`, { method: "POST" }, token);
    },
    /** Latest decoded frame (authenticated blob; the server rate-limits and caches the JPEG). */
    async liveFrameBlob(token: string, id: string, overlay: boolean, signal?: AbortSignal) {
      const res = await fetch(`${API_BASE}/api/v1/cameras/${id}/live/frame.jpg?overlay=${overlay ? 1 : 0}`, {
        headers: { Authorization: `Bearer ${token}` },
        cache: "no-store",
        signal,
      });
      if (!res.ok) throw await parseError(res);
      return res.blob();
    },
    /** Developer-only spatial diagnostics for the last analyzed live frame. */
    liveSpatialDiagnostics(token: string, id: string) {
      return request<{
        frame_seq?: number;
        frame_size?: number[];
        tracks?: Array<Record<string, unknown>>;
        rejections?: Array<Record<string, unknown>>;
        confirmed_crossings?: Array<Record<string, unknown>>;
        zones?: Array<{ id: string; name: string; points: number[][] }>;
        lines?: Array<{
          id: string;
          name: string;
          points: number[][];
          label_a_to_b?: string | null;
          label_b_to_a?: string | null;
        }>;
      }>(`/api/v1/cameras/${id}/live/spatial-diagnostics`, {}, token);
    },
    aiTest(token: string, id: string) {
      return request<{
        run_id: string;
        job_id: string;
        status: string;
        asset_id: string;
        progress?: Record<string, unknown>;
      }>(`/api/v1/cameras/${id}/ai-test`, { method: "POST" }, token);
    },
    aiTestStatus(token: string, id: string) {
      return request<import("@/lib/types").CameraAiTestStatus>(`/api/v1/cameras/${id}/ai-test`, {}, token);
    },
  },

  zones: {
    listForCamera(token: string, cameraId: string) {
      return request<Zone[]>(`/api/v1/cameras/${cameraId}/zones`, {}, token);
    },
    create(token: string, cameraId: string, body: Record<string, unknown>) {
      return request<Zone>(
        `/api/v1/cameras/${cameraId}/zones`,
        { method: "POST", body: JSON.stringify(body) },
        token,
      );
    },
    update(token: string, zoneId: string, body: Record<string, unknown>) {
      return request<Zone>(
        `/api/v1/zones/${zoneId}`,
        { method: "PATCH", body: JSON.stringify(body) },
        token,
      );
    },
    delete(token: string, zoneId: string) {
      return request<void>(`/api/v1/zones/${zoneId}`, { method: "DELETE" }, token);
    },
  },

  lines: {
    listForCamera(token: string, cameraId: string) {
      return request<Line[]>(`/api/v1/cameras/${cameraId}/lines`, {}, token);
    },
    create(token: string, cameraId: string, body: Record<string, unknown>) {
      return request<Line>(
        `/api/v1/cameras/${cameraId}/lines`,
        { method: "POST", body: JSON.stringify(body) },
        token,
      );
    },
    update(token: string, lineId: string, body: Record<string, unknown>) {
      return request<Line>(
        `/api/v1/lines/${lineId}`,
        { method: "PATCH", body: JSON.stringify(body) },
        token,
      );
    },
    delete(token: string, lineId: string) {
      return request<void>(`/api/v1/lines/${lineId}`, { method: "DELETE" }, token);
    },
  },

  rules: {
    list(token: string) {
      return request<Rule[]>("/api/v1/rules", {}, token);
    },
    get(token: string, id: string) {
      return request<Rule>(`/api/v1/rules/${id}`, {}, token);
    },
    create(token: string, body: Record<string, unknown>) {
      return request<Rule>(
        "/api/v1/rules",
        { method: "POST", body: JSON.stringify(body) },
        token,
      );
    },
    update(token: string, id: string, body: Record<string, unknown>) {
      return request<Rule>(
        `/api/v1/rules/${id}`,
        { method: "PATCH", body: JSON.stringify(body) },
        token,
      );
    },
    delete(token: string, id: string) {
      return request<void>(`/api/v1/rules/${id}`, { method: "DELETE" }, token);
    },
    duplicate(token: string, id: string) {
      return request<Rule>(`/api/v1/rules/${id}/duplicate`, { method: "POST" }, token);
    },
    validate(token: string, body: Record<string, unknown>) {
      return request<{ valid: boolean; errors: string[] }>(
        "/api/v1/rules/validate",
        { method: "POST", body: JSON.stringify(body) },
        token,
      );
    },
  },

  ruleTest: {
    start(token: string, cameraId: string, body: Record<string, unknown>) {
      return request<{ session_id: string; expires_at: string; camera_live?: boolean }>(
        `/api/v1/cameras/${cameraId}/rule-test/start`,
        { method: "POST", body: JSON.stringify(body) },
        token,
      );
    },
    status(token: string, cameraId: string) {
      return request<{
        active: boolean;
        session_id?: string | null;
        started_at?: string | null;
        expires_at?: string | null;
        matches?: Array<Record<string, unknown>>;
        match_count?: number;
      }>(`/api/v1/cameras/${cameraId}/rule-test/status`, {}, token);
    },
    stop(token: string, cameraId: string, sessionId?: string | null) {
      return request<{
        active: boolean;
        session_id?: string | null;
        matches?: Array<Record<string, unknown>>;
        match_count?: number;
      }>(
        `/api/v1/cameras/${cameraId}/rule-test/stop`,
        {
          method: "POST",
          body: JSON.stringify(sessionId ? { session_id: sessionId } : {}),
        },
        token,
      );
    },
  },

  geometryHealth(token: string, cameraId: string) {
    return request<{
      orphans: Array<Record<string, unknown>>;
      dangling_rule_refs: Array<Record<string, unknown>>;
    }>(`/api/v1/cameras/${cameraId}/geometry-health`, {}, token);
  },

  events: {
    list(token: string, params?: EventListParams): Promise<EventItem[]> {
      const q = eventListQuery({ ...params, as_list: params?.as_list !== false });
      return request<EventItem[]>(`/api/v1/events${q}`, {}, token);
    },
    listPage(token: string, params?: EventListParams): Promise<EventListEnvelope> {
      const q = eventListQuery({ ...params, as_list: false });
      return request<EventListEnvelope>(`/api/v1/events${q}`, {}, token);
    },
    counts(
      token: string,
      params?: {
        camera_id?: string;
        severity?: string;
        exclude_lab?: boolean;
        created_from?: string;
        created_to?: string;
      },
    ) {
      const q = new URLSearchParams();
      if (params?.camera_id) q.set("camera_id", params.camera_id);
      if (params?.severity) q.set("severity", params.severity);
      if (params?.exclude_lab) q.set("exclude_lab", "true");
      if (params?.created_from) q.set("created_from", params.created_from);
      if (params?.created_to) q.set("created_to", params.created_to);
      const suffix = q.toString() ? `?${q}` : "";
      return request<EventCounts>(`/api/v1/events/counts${suffix}`, {}, token);
    },
    reconcile(
      token: string,
      body: {
        since_created_at?: string | null;
        since_id?: string | null;
        known?: Array<{ id: string; revision: number }>;
        limit?: number;
      },
    ) {
      return request<{
        events: EventItem[];
        stale_ids: string[];
        server_time: string;
      }>(`/api/v1/events/reconcile`, { method: "POST", body: JSON.stringify(body) }, token);
    },
    get(token: string, id: string) {
      return request<EventItem>(`/api/v1/events/${id}`, {}, token);
    },
    activity(token: string, id: string) {
      return request<EventActivityItem[]>(`/api/v1/events/${id}/activity`, {}, token);
    },
    claim(token: string, id: string, expectedRevision?: number | null) {
      return request<EventItem>(
        `/api/v1/events/${id}/claim`,
        {
          method: "POST",
          body: JSON.stringify({ expected_revision: expectedRevision ?? null }),
        },
        token,
      );
    },
    assign(
      token: string,
      id: string,
      body: { assignee_user_id: string; note?: string; expected_revision?: number | null },
    ) {
      return request<EventItem>(
        `/api/v1/events/${id}/assign`,
        { method: "POST", body: JSON.stringify(body) },
        token,
      );
    },
    addNote(token: string, id: string, text: string, expectedRevision?: number | null) {
      return request<EventItem>(
        `/api/v1/events/${id}/notes`,
        {
          method: "POST",
          body: JSON.stringify({ text, expected_revision: expectedRevision ?? null }),
        },
        token,
      );
    },
    resolve(
      token: string,
      id: string,
      body: {
        disposition: EventResolutionDisposition | string;
        reason?: string | null;
        expected_revision?: number | null;
      },
    ) {
      return request<EventItem>(
        `/api/v1/events/${id}/resolve`,
        { method: "POST", body: JSON.stringify(body) },
        token,
      );
    },
    reopen(token: string, id: string, reason: string, expectedRevision?: number | null) {
      return request<EventItem>(
        `/api/v1/events/${id}/reopen`,
        {
          method: "POST",
          body: JSON.stringify({ reason, expected_revision: expectedRevision ?? null }),
        },
        token,
      );
    },
    acknowledge(token: string, id: string) {
      return request<{ id: string; state: string; revision?: number }>(
        `/api/v1/events/${id}/acknowledge`,
        { method: "PATCH" },
        token,
      );
    },
    async snapshotBlob(token: string, id: string) {
      const res = await fetch(`${API_BASE}/api/v1/events/${id}/snapshot`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error("snapshot_unavailable");
      return res.blob();
    },
    async clipBlob(token: string, id: string) {
      const res = await fetch(`${API_BASE}/api/v1/events/${id}/clip`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error("clip_unavailable");
      const blob = await res.blob();
      // Browsers need an explicit video MIME for <video> blob URLs
      if (blob.type && blob.type.startsWith("video/")) return blob;
      return new Blob([blob], { type: "video/mp4" });
    },
    evidence(token: string, id: string) {
      return request<EventEvidence>(`/api/v1/events/${id}/evidence`, {}, token);
    },
    async clipDownload(token: string, id: string) {
      const res = await fetch(`${API_BASE}/api/v1/events/${id}/clip/download`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error("clip_download_unavailable");
      return res.blob();
    },
  },

  metrics: {
    summary(token: string, filters: MetricFilters = {}) {
      return request<MetricsSummary>(`/api/v1/metrics/summary${metricQuery(filters)}`, {}, token);
    },
    timeseries(token: string, metricType: MetricType, bucket: MetricBucket, filters: MetricFilters = {}) {
      return request<MetricsTimeseries>(
        `/api/v1/metrics/timeseries${metricQuery(filters, { metric_type: metricType, bucket })}`,
        {},
        token,
      );
    },
    breakdown(token: string, metricType: MetricType, by: MetricBreakdownBy, filters: MetricFilters = {}) {
      return request<MetricsBreakdown>(
        `/api/v1/metrics/breakdown${metricQuery(filters, { metric_type: metricType, by })}`,
        {},
        token,
      );
    },
    catalog(token: string) {
      return request<{
        categories: Array<{ id: string; label_he: string }>;
        metrics: Array<{
          id: string;
          label_he: string;
          description_he: string;
          category: string;
          selectable: boolean;
          availability: string;
          required_parameters?: string[];
          geometry?: string[];
        }>;
        windows: string[];
      }>("/api/v1/metrics/catalog", {}, token);
    },
    readings(token: string, cameraId: string, window?: string) {
      const q = new URLSearchParams({ camera_id: cameraId });
      if (window) q.set("window", window);
      return request<{ camera_id: string; items: import("@/lib/metric-wizard/types").MetricReading[] }>(
        `/api/v1/metrics/readings?${q.toString()}`,
        {},
        token,
      );
    },
    reading(token: string, definitionId: string, window?: string) {
      const q = window ? `?window=${encodeURIComponent(window)}` : "";
      return request<import("@/lib/metric-wizard/types").MetricReading>(
        `/api/v1/metric-definitions/${definitionId}/reading${q}`,
        {},
        token,
      );
    },
    evaluate(token: string, params: Record<string, string | number | undefined | null>) {
      const q = new URLSearchParams();
      for (const [key, value] of Object.entries(params)) {
        if (value !== undefined && value !== null && value !== "") q.set(key, String(value));
      }
      return request<import("@/lib/metric-wizard/types").MetricReading>(`/api/v1/metrics/evaluate?${q.toString()}`, {}, token);
    },
  },

  metricPreferences: {
    get(token: string, cameraId: string) {
      return request<{
        camera_id: string;
        items: Array<{
          metric_definition_id: string;
          window_id: string;
          visible_on_canvas: boolean;
          display_order: number;
          chart_type: string;
        }>;
      }>(`/api/v1/cameras/${cameraId}/metric-preferences`, {}, token);
    },
    put(
      token: string,
      cameraId: string,
      items: Array<{
        metric_definition_id: string;
        window_id: string;
        visible_on_canvas: boolean;
        display_order: number;
        chart_type?: string;
      }>,
    ) {
      return request(`/api/v1/cameras/${cameraId}/metric-preferences`, { method: "PUT", body: JSON.stringify({ items }) }, token);
    },
  },

  /** Persisted Metric Definitions (what the camera continuously measures). */
  metricDefinitions: {
    list(token: string, cameraId: string) {
      return request<MetricDefinition[]>(`/api/v1/cameras/${cameraId}/metrics`, {}, token);
    },
    create(token: string, cameraId: string, body: Record<string, unknown>) {
      return request<MetricDefinition>(
        `/api/v1/cameras/${cameraId}/metrics`,
        { method: "POST", body: JSON.stringify(body) },
        token,
      );
    },
    get(token: string, id: string) {
      return request<MetricDefinition>(`/api/v1/metric-definitions/${id}`, {}, token);
    },
    update(token: string, id: string, body: Record<string, unknown>) {
      return request<MetricDefinition>(
        `/api/v1/metric-definitions/${id}`,
        { method: "PATCH", body: JSON.stringify(body) },
        token,
      );
    },
    delete(token: string, id: string) {
      return request<void>(`/api/v1/metric-definitions/${id}`, { method: "DELETE" }, token);
    },
  },

  simulate: {
    scenario(token: string, body: Record<string, unknown>) {
      return request<{ detections_published: number; event_ids: string[] }>(
        "/api/v1/simulate/scenario",
        { method: "POST", body: JSON.stringify(body) },
        token,
      );
    },
  },

  videoLab: {
    list(token: string) {
      return request<import("@/lib/types").VideoLabAsset[]>("/api/v1/video-lab/assets", {}, token);
    },
    async upload(token: string, file: File, nameHe: string, location?: string) {
      const form = new FormData();
      form.append("file", file);
      form.append("name_he", nameHe);
      if (location) form.append("location", location);
      const res = await fetch(`${API_BASE}/api/v1/video-lab/assets`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
        body: form,
      });
      if (!res.ok) throw await parseError(res);
      return res.json() as Promise<import("@/lib/types").VideoLabAsset>;
    },
    get(token: string, id: string) {
      return request<import("@/lib/types").VideoLabAsset>(`/api/v1/video-lab/assets/${id}`, {}, token);
    },
    delete(token: string, id: string) {
      return request<{ status: string }>(`/api/v1/video-lab/assets/${id}`, { method: "DELETE" }, token);
    },
    analyze(token: string, id: string) {
      return request<import("@/lib/types").VideoLabJob>(
        `/api/v1/video-lab/assets/${id}/analyze`,
        { method: "POST" },
        token,
      );
    },
    simulate(
      token: string,
      id: string,
      body?: {
        mode?: "realtime" | "accelerated";
        execution_provider?: "auto" | "cuda" | "cpu";
        frame_stride?: number;
        test_start_datetime?: string;
        enable_semantic_shared?: boolean;
        semantic_index_policy?: "baseline" | "efficient";
        semantic_sample_interval_sec?: number;
      },
    ) {
      return request<import("@/lib/types").SimulationSession>(
        `/api/v1/video-lab/assets/${id}/simulate`,
        { method: "POST", body: JSON.stringify(body ?? {}) },
        token,
      );
    },
    getSimulation(token: string, sessionId: string) {
      return request<import("@/lib/types").SimulationSession>(
        `/api/v1/video-lab/simulate/${sessionId}`,
        {},
        token,
      );
    },
    pauseSimulation(token: string, sessionId: string) {
      return request<import("@/lib/types").SimulationSession>(
        `/api/v1/video-lab/simulate/${sessionId}/pause`,
        { method: "POST" },
        token,
      );
    },
    resumeSimulation(token: string, sessionId: string) {
      return request<import("@/lib/types").SimulationSession>(
        `/api/v1/video-lab/simulate/${sessionId}/resume`,
        { method: "POST" },
        token,
      );
    },
    stopSimulation(token: string, sessionId: string) {
      return request<import("@/lib/types").SimulationSession>(
        `/api/v1/video-lab/simulate/${sessionId}/stop`,
        { method: "POST" },
        token,
      );
    },
    getJob(token: string, jobId: string) {
      return request<import("@/lib/types").VideoLabJob>(`/api/v1/video-lab/jobs/${jobId}`, {}, token);
    },
    async videoBlob(token: string, id: string) {
      const res = await fetch(`${API_BASE}/api/v1/video-lab/assets/${id}/video`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw await parseError(res);
      return res.blob();
    },
    async previewBlob(token: string, id: string) {
      const res = await fetch(`${API_BASE}/api/v1/video-lab/assets/${id}/preview`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw await parseError(res);
      return res.blob();
    },
    async frameBlob(token: string, jobId: string, imageKey: string) {
      const res = await fetch(`${API_BASE}/api/v1/video-lab/jobs/${jobId}/frames/${encodeURIComponent(imageKey)}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw await parseError(res);
      return res.blob();
    },
    async trackImageBlob(token: string, jobId: string, trackId: number) {
      const res = await fetch(`${API_BASE}/api/v1/video-lab/jobs/${jobId}/tracks/${trackId}/image`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw await parseError(res);
      return res.blob();
    },
    listRuns(token: string, assetId: string) {
      return request<import("@/lib/types").BenchmarkHistoryItem[]>(
        `/api/v1/video-lab/assets/${assetId}/runs`,
        {},
        token,
      );
    },
    getRun(token: string, runId: string) {
      return request<import("@/lib/types").BenchmarkRun>(`/api/v1/video-lab/runs/${runId}`, {}, token);
    },
    latestSuccessfulRuns(token: string) {
      return request<{ by_camera: Record<string, string> }>(
        `/api/v1/video-lab/latest-successful-runs`,
        {},
        token,
      );
    },

    getRunDebug(token: string, runId: string) {
      return request<{
        run_id: string;
        job_id: string;
        asset_id: string;
        camera_id: string;
        debug_mode: boolean;
        debug: import("@/lib/types").AiTestDebugBundle;
        events_created?: number;
        hits?: unknown[];
        rule_checks?: unknown[];
      }>(`/api/v1/video-lab/runs/${runId}/debug`, {}, token);
    },
    setTrackReview(
      token: string,
      runId: string,
      trackId: number,
      reviewStatus: import("@/lib/types").TrackReviewStatus,
    ) {
      return request<import("@/lib/types").BenchmarkRun>(
        `/api/v1/video-lab/runs/${runId}/tracks/${trackId}/review`,
        { method: "PATCH", body: JSON.stringify({ review_status: reviewStatus }) },
        token,
      );
    },
  },

  semantic: {
    status(token: string) {
      return request<import("@/lib/types-semantic").SemanticStatus>("/api/v1/semantic/status", {}, token);
    },
    listIndexes(token: string) {
      return request<import("@/lib/types-semantic").SemanticIndexAsset[]>(
        "/api/v1/semantic/indexes",
        {},
        token,
      );
    },
    startIndex(
      token: string,
      body: {
        asset_ids: string[];
        sample_interval_sec: number;
        execution_provider: "auto" | "cuda" | "cpu";
        index_mode?: "scene" | "object" | "hybrid";
      },
    ) {
      return request<{ jobs: import("@/lib/types-semantic").SemanticIndexJob[] }>(
        "/api/v1/semantic/index",
        { method: "POST", body: JSON.stringify(body) },
        token,
      );
    },
    getJob(token: string, jobId: string) {
      return request<import("@/lib/types-semantic").SemanticIndexJob>(
        `/api/v1/semantic/jobs/${jobId}`,
        {},
        token,
      );
    },
    cancelJob(token: string, jobId: string) {
      return request<import("@/lib/types-semantic").SemanticIndexJob>(
        `/api/v1/semantic/jobs/${jobId}/cancel`,
        { method: "POST" },
        token,
      );
    },
    deleteIndex(token: string, assetId: string) {
      return request<{ asset_id: string; vectors_removed: number }>(
        `/api/v1/semantic/indexes/${assetId}`,
        { method: "DELETE" },
        token,
      );
    },
    reindex(
      token: string,
      assetId: string,
      body: {
        sample_interval_sec?: number;
        execution_provider?: "auto" | "cuda" | "cpu";
        index_mode?: "scene" | "object" | "hybrid";
      } = {},
    ) {
      return request<import("@/lib/types-semantic").SemanticIndexJob>(
        `/api/v1/semantic/indexes/${assetId}/reindex`,
        { method: "POST", body: JSON.stringify(body) },
        token,
      );
    },
    search(
      token: string,
      body: {
        query: string;
        asset_ids?: string[] | null;
        limit?: number;
        dedup_window_sec?: number;
        search_mode?: "auto" | "object" | "scene";
        class_filter?: string[] | null;
        color_filter?: string | null;
        include_weak?: boolean;
      },
    ) {
      return request<import("@/lib/types-semantic").SemanticSearchResponse>(
        "/api/v1/semantic/search",
        { method: "POST", body: JSON.stringify(body) },
        token,
      );
    },
    async thumbnailBlob(token: string, thumbnailUrl: string) {
      const res = await fetch(`${API_BASE}${thumbnailUrl}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw await parseError(res);
      return res.blob();
    },
    warmup(token: string, execution_provider: "auto" | "cuda" | "cpu" = "auto") {
      return request<Record<string, unknown>>(
        `/api/v1/semantic/warmup?execution_provider=${execution_provider}`,
        { method: "POST" },
        token,
      );
    },
  },
};
