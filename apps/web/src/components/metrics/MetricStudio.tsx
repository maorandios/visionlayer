"use client";

import { useEffect, useMemo, useState } from "react";
import { LineMetricSetup } from "@/components/metrics/LineMetricSetup";
import { PolygonEditor } from "@/components/zones/PolygonEditor";
import { api } from "@/lib/api";
import { availabilityLabel, formatMetricValue, WINDOW_LABELS } from "@/lib/metric-display";
import type { MetricDefinition } from "@/lib/metric-wizard/types";
import type { Point } from "@/lib/polygon";
import type { Line, Rule, Zone } from "@/lib/types";
import {
  METRIC_TYPES,
  OBJECT_TYPES,
  OBJECT_TYPE_LABELS,
  metricTypeConfig,
  type MetricDefType,
  type VisionObjectType,
} from "@/lib/vision-capabilities";
import { useAuth } from "@/providers/AuthProvider";

const CATEGORIES: { id: string; label: string; types: MetricDefType[] }[] = [
  {
    id: "presence",
    label: "נוכחות ותפוסה",
    types: ["camera_objects_current", "occupancy_current", "occupancy_peak", "occupancy_avg", "occupancy_above"],
  },
  {
    id: "movement",
    label: "תנועה וספירה",
    types: ["line_crossings", "entries", "exits", "zone_entries", "zone_exits", "objects_observed", "movement_rate"],
  },
  { id: "dwell", label: "שהייה", types: ["dwell_avg", "dwell_max", "dwell_active", "dwell_completed_over", "dwell_active_over"] },
  { id: "trends", label: "מגמות פעילות", types: ["activity_by_bucket", "peak_activity_period", "period_comparison"] },
  { id: "security", label: "אנליטיקת אבטחה", types: ["alerts_total", "alerts_by_severity", "alerts_by_rule"] },
];

const THRESHOLD_TYPES = new Set(["occupancy_above", "dwell_completed_over", "dwell_active_over"]);
const LIVE_TYPES = new Set(["camera_objects_current", "occupancy_current", "dwell_active", "dwell_active_over"]);

type Props = {
  cameraId: string;
  cameraName: string;
  zones: Zone[];
  lines: Line[];
  metrics?: MetricDefinition[];
  rules?: Rule[];
  initial?: MetricDefinition | null;
  onCancel: () => void;
  onSaved: () => void;
  onGeometryChanged?: () => void;
};

function asPoints(points: number[][]): Point[] {
  return points.map((point) => [point[0], point[1]] as Point);
}

export function MetricStudio({
  cameraId,
  cameraName,
  zones,
  lines,
  metrics = [],
  rules = [],
  initial,
  onCancel,
  onSaved,
  onGeometryChanged,
}: Props) {
  const { token } = useAuth();
  const [step, setStep] = useState(1);
  const [category, setCategory] = useState<string | null>(null);
  const [metricType, setMetricType] = useState<MetricDefType | null>(initial?.metric_type ?? null);
  const [objectType, setObjectType] = useState<VisionObjectType | null>(
    initial?.object_type && initial.object_type !== "any" ? initial.object_type : null,
  );
  const [zoneId, setZoneId] = useState<string | null>(initial?.zone_id ?? null);
  const [lineId, setLineId] = useState<string | null>(initial?.line_id ?? null);
  const [direction, setDirection] = useState<"any" | "a_to_b" | "b_to_a" | null>(initial?.direction ?? null);
  const [threshold, setThreshold] = useState(String(initial?.params?.threshold_seconds ?? initial?.params?.threshold ?? "30"));
  const [windowId, setWindowId] = useState(String(initial?.params?.window ?? "last_15m"));
  const [name, setName] = useState(initial?.name ?? "");
  const [showOnCanvas, setShowOnCanvas] = useState(false);
  const [preview, setPreview] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [drawingZone, setDrawingZone] = useState(false);
  const [draftPoints, setDraftPoints] = useState<Point[]>([]);
  const [zoneName, setZoneName] = useState("אזור חדש");
  const [editingZone, setEditingZone] = useState(false);
  const [createdLineId, setCreatedLineId] = useState<string | null>(null);
  const [localZones, setLocalZones] = useState(zones);
  const [localLines, setLocalLines] = useState(lines);

  useEffect(() => setLocalZones(zones), [zones]);
  useEffect(() => setLocalLines(lines), [lines]);

  const cfg = metricType ? metricTypeConfig(metricType) : null;
  const categoryMetrics = useMemo(
    () => METRIC_TYPES.filter((item) => CATEGORIES.find((cat) => cat.id === category)?.types.includes(item.id)),
    [category],
  );
  const alerts = Boolean(metricType?.startsWith("alerts_"));
  const needsThreshold = Boolean(metricType && THRESHOLD_TYPES.has(metricType));

  function sharedZone(id: string | null): boolean {
    if (!id) return false;
    const usedByMetric = metrics.some((metric) => metric.zone_id === id && metric.id !== initial?.id);
    const usedByRule = rules.some((rule) => rule.conditions?.zone_id === id);
    return usedByMetric || usedByRule;
  }

  function sharedLine(id: string | null): boolean {
    if (!id) return false;
    const usedByMetric = metrics.some((metric) => metric.line_id === id && metric.id !== initial?.id);
    const usedByRule = rules.some((rule) => rule.conditions?.line_id === id);
    return usedByMetric || usedByRule;
  }

  async function cancel() {
    if (token && createdLineId) {
      await api.lines.delete(token, createdLineId).catch(() => undefined);
    }
    onCancel();
  }

  async function loadPreview() {
    if (!token || !metricType) return;
    try {
      const reading = await api.metrics.evaluate(token, {
        metric_type: metricType,
        camera_id: cameraId,
        zone_id: zoneId,
        line_id: lineId,
        object_type: alerts ? "any" : objectType,
        direction,
        threshold: needsThreshold ? Number(threshold) : undefined,
        window: LIVE_TYPES.has(metricType) ? "last_15m" : windowId,
      });
      const value = formatMetricValue(reading);
      setPreview(value === "—" ? `${availabilityLabel(reading)}. המדידה תיאסף מעכשיו אם אין היסטוריה.` : `${value} · ${availabilityLabel(reading)}`);
    } catch {
      setPreview("אין עדיין היסטוריה. המדידה תיאסף מעכשיו.");
    }
  }

  async function save() {
    if (!token || !metricType || !cfg) return;
    const resolvedObject = alerts ? "any" : objectType;
    if (!resolvedObject) {
      setError("בחרו אובייקטים");
      return;
    }
    if ((cfg.spatial === "zone" || (cfg.spatial === "flexible" && zoneId)) && !zoneId && draftPoints.length < 3) {
      setError("בחרו אזור");
      return;
    }
    if (cfg.spatial === "line" && !lineId) {
      setError("בחרו קו");
      return;
    }
    if (cfg.direction === true && direction !== "a_to_b" && direction !== "b_to_a") {
      setError("בחרו כיוון");
      return;
    }
    if (needsThreshold && !(Number(threshold) > 0)) {
      setError("הזינו סף חיובי");
      return;
    }
    setSaving(true);
    setError(null);
    try {
      let savedZoneId = zoneId;
      if (draftPoints.length >= 3 && (drawingZone || !zoneId)) {
        const created = await api.zones.create(token, cameraId, {
          name: zoneName.trim() || "אזור חדש",
          kind: "polygon",
          points: draftPoints,
          enabled: true,
        });
        savedZoneId = created.id;
        onGeometryChanged?.();
      } else if (editingZone && zoneId && draftPoints.length >= 3 && !sharedZone(zoneId)) {
        await api.zones.update(token, zoneId, { points: draftPoints });
        onGeometryChanged?.();
      }
      const payload = {
        name: name.trim() || cfg.label,
        metric_type: metricType,
        object_type: resolvedObject,
        scope_type: cfg.spatial === "line" || lineId ? "line" : cfg.spatial === "zone" || savedZoneId ? "zone" : "camera",
        zone_id: savedZoneId,
        line_id: lineId,
        direction: cfg.spatial === "line" || lineId ? direction ?? "any" : null,
        enabled: true,
        params: {
          window: windowId,
          ...(needsThreshold ? { threshold_seconds: Number(threshold) } : {}),
        },
      };
      const saved = initial
        ? await api.metricDefinitions.update(token, initial.id, payload)
        : await api.metricDefinitions.create(token, cameraId, payload);
      if (showOnCanvas) {
        const prefs = await api.metricPreferences.get(token, cameraId).catch(() => ({ items: [] }));
        const items = prefs.items.filter((item) => item.metric_definition_id !== saved.id);
        const visible = items.filter((item) => item.visible_on_canvas).length;
        items.push({
          metric_definition_id: saved.id,
          window_id: windowId,
          visible_on_canvas: visible < 5,
          display_order: items.length,
          chart_type: "kpi",
        });
        await api.metricPreferences.put(token, cameraId, items);
      }
      setCreatedLineId(null);
      onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : "השמירה נכשלה");
    } finally {
      setSaving(false);
    }
  }

  const selectedZone = localZones.find((zone) => zone.id === zoneId);

  return (
    <div className="flex h-full flex-col gap-3 p-3" dir="rtl" data-testid="metric-studio">
      <div className="flex items-center justify-between">
        <p className="text-[13px] text-ink-muted">שלב {step} מתוך 5</p>
        <button type="button" className="text-[12px] text-ink-faint" onClick={() => void cancel()}>
          ביטול
        </button>
      </div>

      {step === 1 ? (
        <section className="space-y-2" data-testid="metric-step-category">
          <h3 className="text-[15px] text-ink">מה תרצו למדוד?</h3>
          <div className="grid grid-cols-1 gap-2">
            {CATEGORIES.map((item) => (
              <button
                key={item.id}
                type="button"
                data-testid={`metric-category-${item.id}`}
                onClick={() => {
                  setCategory(item.id);
                  setMetricType(null);
                }}
                className={`rounded-[10px] px-3 py-2 text-right text-[13px] ${category === item.id ? "bg-[#1C2021] text-[#58C5A6]" : "bg-[#101213] text-ink"}`}
              >
                {item.label}
              </button>
            ))}
          </div>
          {category ? (
            <div className="space-y-2 pt-2">
              {categoryMetrics.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  data-testid={`metric-type-${item.id}`}
                  onClick={() => {
                    setMetricType(item.id);
                    setStep(2);
                  }}
                  className="w-full rounded-[10px] bg-[#101213] px-3 py-2 text-right"
                >
                  <span className="block text-[13px] text-ink">{item.label}</span>
                  <span className="block text-[12px] text-ink-faint">{item.description}</span>
                </button>
              ))}
            </div>
          ) : null}
        </section>
      ) : null}

      {step === 2 ? (
        <section className="space-y-2" data-testid="metric-step-object">
          <h3 className="text-[15px] text-ink">אילו אובייקטים למדוד?</h3>
          {alerts ? (
            <p className="text-[13px] text-ink-muted">מדד אבטחה סופר התראות תפעוליות. אין צורך בסוג זיהוי.</p>
          ) : (
            <div className="grid grid-cols-2 gap-2">
              {OBJECT_TYPES.map((item) => (
                <button
                  key={item}
                  type="button"
                  onClick={() => setObjectType(item)}
                  className={`rounded-[10px] px-3 py-2 text-[13px] ${objectType === item ? "bg-[#1C2021] text-[#58C5A6]" : "bg-[#101213] text-ink"}`}
                >
                  {OBJECT_TYPE_LABELS[item]}
                </button>
              ))}
            </div>
          )}
          <button type="button" className="rounded-[8px] bg-[#58C5A6] px-3 py-2 text-[13px] text-[#0B0D0E]" onClick={() => setStep(3)}>
            המשך
          </button>
        </section>
      ) : null}

      {step === 3 ? (
        <section className="space-y-2" data-testid="metric-step-place">
          <h3 className="text-[15px] text-ink">איפה למדוד?</h3>
          <p className="text-[12px] text-ink-faint">{cameraName}</p>
          {cfg?.spatial === "camera" ? <p className="text-[13px] text-ink-muted">המדידה חלה על כל שדה הראייה.</p> : null}
          {cfg?.spatial === "zone" || cfg?.spatial === "optional_zone" || cfg?.spatial === "flexible" ? (
            <div className="space-y-1">
              {cfg.spatial !== "zone" ? (
                <button
                  type="button"
                  onClick={() => {
                    setZoneId(null);
                    setLineId(null);
                    setDrawingZone(false);
                  }}
                  className="w-full rounded-[8px] bg-[#101213] px-3 py-2 text-right text-[13px] text-ink"
                >
                  כל המצלמה
                </button>
              ) : null}
              {localZones.map((zone) => (
                <button
                  key={zone.id}
                  type="button"
                  onClick={() => {
                    setZoneId(zone.id);
                    setLineId(null);
                    setDrawingZone(false);
                    setEditingZone(false);
                    setDraftPoints([]);
                  }}
                  className={`w-full rounded-[8px] px-3 py-2 text-right text-[13px] ${zoneId === zone.id ? "bg-[#1C2021] text-[#58C5A6]" : "bg-[#101213] text-ink"}`}
                >
                  {zone.name}
                </button>
              ))}
              <button
                type="button"
                data-testid="metric-new-zone"
                onClick={() => {
                  setDrawingZone(true);
                  setEditingZone(false);
                  setZoneId(null);
                  setDraftPoints([]);
                }}
                className="w-full rounded-[8px] bg-[#101213] px-3 py-2 text-right text-[13px] text-[#58C5A6]"
              >
                אזור חדש על הפריים
              </button>
              {zoneId && !sharedZone(zoneId) ? (
                <button
                  type="button"
                  onClick={() => {
                    setEditingZone(true);
                    setDrawingZone(false);
                    setDraftPoints(asPoints(selectedZone?.points ?? []));
                  }}
                  className="text-[12px] text-ink-muted"
                >
                  עריכת האזור
                </button>
              ) : null}
              {zoneId && sharedZone(zoneId) ? (
                <p className="text-[12px] text-ink-faint">האזור משותף לחוק או למדד אחר. הגאומטריה לא תשתנה מכאן.</p>
              ) : null}
            </div>
          ) : null}
          {drawingZone || editingZone ? (
            <div className="space-y-2" data-testid="metric-zone-draw">
              <input
                className="w-full rounded-[8px] bg-[#1C2021] px-2 py-2 text-[13px] text-ink"
                value={zoneName}
                onChange={(event) => setZoneName(event.target.value)}
              />
              <PolygonEditor points={draftPoints} onChange={setDraftPoints} />
            </div>
          ) : null}
          {cfg?.spatial === "line" || (cfg?.spatial === "flexible" && !zoneId) ? (
            <div data-testid="metric-line-setup">
              {cfg.spatial === "flexible" ? <p className="text-[12px] text-ink-faint">או בחרו קו קיים / ציירו קו חדש.</p> : null}
              {localLines.map((line) => (
                <button
                  key={line.id}
                  type="button"
                  onClick={() => {
                    setLineId(line.id);
                    setZoneId(null);
                  }}
                  className={`mb-1 w-full rounded-[8px] px-3 py-2 text-right text-[13px] ${lineId === line.id ? "bg-[#1C2021] text-[#58C5A6]" : "bg-[#101213] text-ink"}`}
                >
                  {line.name}
                  {sharedLine(line.id) ? " · משותף" : ""}
                </button>
              ))}
              <LineMetricSetup
                mode={metricType === "entries" ? "entry" : metricType === "exits" ? "exit" : "crossing"}
                cameraId={cameraId}
                objectType={objectType ?? "person"}
                contextTitle={cfg.label}
                existingLines={localLines}
                initialLineId={lineId}
                initialDirection={direction}
                embedded
                onComplete={(result) => {
                  setLineId(result.lineId);
                  setDirection(result.direction);
                  setZoneId(null);
                  if (result.created) setCreatedLineId(result.lineId);
                  setLocalLines((rows) => (rows.some((row) => row.id === result.line.id) ? rows : [...rows, result.line]));
                  onGeometryChanged?.();
                }}
              />
              {lineId && sharedLine(lineId) ? (
                <p className="text-[12px] text-ink-faint">הקו משותף. אפשר לבחור כיוון בלי לשנות את הגאומטריה.</p>
              ) : null}
            </div>
          ) : null}
          {cfg?.spatial === "line" || lineId ? (
            <div className="flex gap-2" data-testid="metric-direction">
              {(["a_to_b", "b_to_a", "any"] as const).map((item) => (
                <button
                  key={item}
                  type="button"
                  onClick={() => setDirection(item)}
                  className={`rounded-[8px] px-2 py-1 text-[12px] ${direction === item ? "bg-[#1C2021] text-[#58C5A6]" : "bg-[#101213] text-ink"}`}
                >
                  {item === "any" ? "שני הכיוונים" : item === "a_to_b" ? "כיוון א" : "כיוון ב"}
                </button>
              ))}
            </div>
          ) : null}
          <button type="button" className="rounded-[8px] bg-[#58C5A6] px-3 py-2 text-[13px] text-[#0B0D0E]" onClick={() => setStep(4)}>
            המשך
          </button>
        </section>
      ) : null}

      {step === 4 ? (
        <section className="space-y-2" data-testid="metric-step-params">
          <h3 className="text-[15px] text-ink">פרמטרי מדידה</h3>
          {metricType && LIVE_TYPES.has(metricType) ? (
            <p className="text-[13px] text-ink-muted">ערך חי אינו משתנה לפי חלון היסטורי.</p>
          ) : (
            <label className="block text-[12px] text-ink-faint">
              חלון ברירת מחדל
              <select className="mt-1 w-full rounded-[8px] bg-[#1C2021] px-2 py-2 text-ink" value={windowId} onChange={(e) => setWindowId(e.target.value)}>
                <option value="last_15m">15 דקות אחרונות</option>
                <option value="last_1h">שעה אחרונה</option>
                <option value="today">היום</option>
                <option value="last_24h">24 שעות</option>
              </select>
            </label>
          )}
          {needsThreshold ? (
            <label className="block text-[12px] text-ink-faint">
              {metricType === "occupancy_above" ? "סף תפוסה" : "סף שהייה בשניות"}
              <input className="mt-1 w-full rounded-[8px] bg-[#1C2021] px-2 py-2 text-ink" value={threshold} onChange={(e) => setThreshold(e.target.value)} />
            </label>
          ) : null}
          <button
            type="button"
            className="rounded-[8px] bg-[#58C5A6] px-3 py-2 text-[13px] text-[#0B0D0E]"
            onClick={() => {
              setStep(5);
              void loadPreview();
            }}
          >
            המשך
          </button>
        </section>
      ) : null}

      {step === 5 ? (
        <section className="space-y-2" data-testid="metric-step-review">
          <h3 className="text-[15px] text-ink">סקירה ותצוגה</h3>
          <input className="w-full rounded-[8px] bg-[#1C2021] px-2 py-2 text-[13px] text-ink" value={name} placeholder={cfg?.label} onChange={(e) => setName(e.target.value)} />
          <p className="text-[13px] text-ink-muted">
            {cfg?.label} · {cameraName} · {objectType ? OBJECT_TYPE_LABELS[objectType] : "התראות"} · {WINDOW_LABELS[windowId] ?? windowId}
            {needsThreshold ? ` · סף ${threshold}` : ""}
          </p>
          <p className="text-[13px] text-ink" data-testid="metric-preview">
            {preview ?? "בודק אם יש ערך אמיתי…"}
          </p>
          <label className="flex items-center gap-2 text-[13px] text-ink">
            <input type="checkbox" checked={showOnCanvas} onChange={(e) => setShowOnCanvas(e.target.checked)} />
            הצגה על הפריים
          </label>
          {error ? <p className="text-[12px] text-[#E5484D]">{error}</p> : null}
          <button type="button" disabled={saving} className="w-full rounded-[8px] bg-[#58C5A6] px-3 py-2 text-[13px] text-[#0B0D0E]" onClick={() => void save()}>
            שמירה
          </button>
        </section>
      ) : null}
    </div>
  );
}
