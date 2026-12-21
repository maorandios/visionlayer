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

const CATEGORIES: { id: string; label: string; hint: string; types: MetricDefType[] }[] = [
  {
    id: "presence",
    label: "נוכחות ותפוסה",
    hint: "כמה אובייקטים נמצאים עכשיו, או לאורך זמן",
    types: ["camera_objects_current", "occupancy_current", "occupancy_peak", "occupancy_avg", "occupancy_above"],
  },
  {
    id: "movement",
    label: "תנועה וספירה",
    hint: "כניסות, יציאות וחציות קו או אזור",
    types: ["line_crossings", "entries", "exits", "zone_entries", "zone_exits", "objects_observed", "movement_rate"],
  },
  {
    id: "dwell",
    label: "שהייה",
    hint: "כמה זמן אובייקטים נשארים באזור",
    types: ["dwell_avg", "dwell_max", "dwell_active", "dwell_completed_over", "dwell_active_over"],
  },
  {
    id: "trends",
    label: "מגמות פעילות",
    hint: "שינוי, שיא והשוואה לאורך זמן",
    types: ["activity_by_bucket", "peak_activity_period", "period_comparison"],
  },
  {
    id: "security",
    label: "אנליטיקת אבטחה",
    hint: "ספירה ופילוח של התראות תפעוליות",
    types: ["alerts_total", "alerts_by_severity", "alerts_by_rule"],
  },
];

const THRESHOLD_TYPES = new Set(["occupancy_above", "dwell_completed_over", "dwell_active_over"]);
const LIVE_TYPES = new Set(["camera_objects_current", "occupancy_current", "dwell_active", "dwell_active_over"]);

const STEPS = [
  { id: 1, title: "קטגוריה", hint: "בחרו קודם את סוג המדידה." },
  { id: 2, title: "סוג המדד", hint: "בחרו מה בדיוק יימדד." },
  { id: 3, title: "אובייקטים", hint: "בחרו אילו אובייקטים ייספרו." },
  { id: 4, title: "מיקום", hint: "בחרו איפה למדוד על הפריים." },
  { id: 5, title: "פרמטרים", hint: "קבעו חלון זמן, ואם צריך גם סף." },
  { id: 6, title: "סקירה", hint: "בדקו את הסיכום ואז שמרו." },
] as const;

function categoryOf(type: MetricDefType | null | undefined): string | null {
  if (!type) return null;
  return CATEGORIES.find((item) => item.types.includes(type))?.id ?? null;
}

function directionLabel(metricType: MetricDefType | null, direction: "any" | "a_to_b" | "b_to_a" | null): string {
  if (!direction || direction === "any") return "שני הכיוונים";
  if (metricType === "entries") return "כיוון כניסה";
  if (metricType === "exits") return "כיוון יציאה";
  return direction === "a_to_b" ? "כיוון א" : "כיוון ב";
}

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
  const [step, setStep] = useState(initial ? 6 : 1);
  const [category, setCategory] = useState<string | null>(categoryOf(initial?.metric_type));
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
  const [changingLine, setChangingLine] = useState(false);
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
  const visibleSteps = STEPS.filter((item) => !(alerts && item.id === 3));
  const visibleIndex = Math.max(1, visibleSteps.findIndex((item) => item.id === step) + 1);
  const lineConfirmed = Boolean(lineId && direction && !changingLine);
  const cameraWide = Boolean(cfg && cfg.spatial !== "zone" && cfg.spatial !== "line" && !zoneId && !lineId && !drawingZone);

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
  const selectedLine = localLines.find((line) => line.id === lineId);
  const currentStep = STEPS[step - 1] ?? STEPS[0];

  useEffect(() => {
    if (step === 6) void loadPreview();
    // Preview reads the current draft when the review step opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step]);

  function chooseType(nextType: MetricDefType) {
    setMetricType(nextType);
    const next = metricTypeConfig(nextType);
    if (next.spatial === "camera") {
      setZoneId(null);
      setLineId(null);
      setDirection(null);
      setDrawingZone(false);
      setChangingLine(false);
    } else if (next.spatial === "line") {
      setZoneId(null);
      setDrawingZone(false);
      setChangingLine(!(lineId && direction));
    } else if (next.spatial === "flexible") {
      setChangingLine(false);
    } else if (next.spatial === "zone") {
      setLineId(null);
      setDirection(null);
      setChangingLine(false);
    }
    if (nextType.startsWith("alerts_")) setObjectType(null);
  }

  function placeReady(): boolean {
    if (!cfg) return false;
    if (cfg.spatial === "camera") return true;
    if (cfg.spatial === "line") {
      if (!lineConfirmed) return false;
      if (cfg.direction === true) return direction === "a_to_b" || direction === "b_to_a";
      return direction === "any" || direction === "a_to_b" || direction === "b_to_a";
    }
    if (cfg.spatial === "zone") return Boolean(zoneId) || draftPoints.length >= 3;
    if (changingLine) return lineConfirmed;
    if (lineId) return lineConfirmed;
    if (zoneId || draftPoints.length >= 3) return true;
    return cfg.spatial === "flexible" || cfg.spatial === "optional_zone";
  }

  function stepError(): string | null {
    if (step === 1 && !category) return "בחרו קטגוריה";
    if (step === 2 && !metricType) return "בחרו סוג מדד";
    if (step === 3 && !alerts && !objectType) return "בחרו אובייקטים";
    if (step === 4 && !placeReady()) return cfg?.spatial === "line" || changingLine ? "אשרו קו וכיוון" : "בחרו מיקום";
    if (step === 5 && needsThreshold && !(Number(threshold) > 0)) return "הזינו סף חיובי";
    return null;
  }

  function goNext() {
    const problem = stepError();
    if (problem) {
      setError(problem);
      return;
    }
    setError(null);
    if (step === 2 && alerts) {
      setStep(4);
      return;
    }
    if (step === 5) {
      setStep(6);
      return;
    }
    if (step < 6) setStep(step + 1);
  }

  function goBack() {
    setError(null);
    if (step === 1) {
      void cancel();
      return;
    }
    if (step === 4 && alerts) {
      setStep(2);
      return;
    }
    setStep(step - 1);
  }

  return (
    <div className="flex h-full min-h-0 flex-col" dir="rtl" data-testid="metric-studio">
      <div className="shrink-0 space-y-2 border-b border-[#303637] px-3 py-3">
        <div className="flex items-center justify-between gap-3">
          <p className="text-[13px] text-ink">
            שלב {visibleIndex} מתוך {visibleSteps.length} · {currentStep.title}
          </p>
          <button type="button" className="text-[12px] text-ink-faint" onClick={() => void cancel()}>
            ביטול
          </button>
        </div>
        <div className="h-0.5 w-full bg-[#1C2021]">
          <div className="h-0.5 bg-[#58C5A6]" style={{ width: `${(visibleIndex / visibleSteps.length) * 100}%` }} />
        </div>
        <p className="text-[12px] text-ink-faint">{currentStep.hint}</p>
      </div>
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-3 py-3">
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
                  setError(null);
                  if (metricType && !item.types.includes(metricType)) setMetricType(null);
                }}
                className={`rounded-[10px] px-3 py-2 text-right ${category === item.id ? "bg-[#1C2021]" : "bg-[#101213]"}`}
              >
                <span className={`block text-[13px] ${category === item.id ? "text-[#58C5A6]" : "text-ink"}`}>{item.label}</span>
                <span className="block text-[12px] text-ink-faint">{item.hint}</span>
              </button>
            ))}
          </div>
        </section>
      ) : null}

      {step === 2 ? (
        <section className="space-y-2" data-testid="metric-step-type">
          <h3 className="text-[15px] text-ink">{CATEGORIES.find((item) => item.id === category)?.label ?? "סוג המדד"}</h3>
          {categoryMetrics.map((item) => (
            <button
              key={item.id}
              type="button"
              data-testid={`metric-type-${item.id}`}
              onClick={() => chooseType(item.id)}
              className={`w-full rounded-[10px] px-3 py-2 text-right ${metricType === item.id ? "bg-[#1C2021]" : "bg-[#101213]"}`}
            >
              <span className={`block text-[13px] ${metricType === item.id ? "text-[#58C5A6]" : "text-ink"}`}>{item.label}</span>
              <span className="block text-[12px] text-ink-faint">{item.description}</span>
            </button>
          ))}
        </section>
      ) : null}

      {step === 3 ? (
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
        </section>
      ) : null}

      {step === 4 ? (
        <section className="space-y-2" data-testid="metric-step-place">
          <h3 className="text-[15px] text-ink">איפה למדוד?</h3>
          <p className="text-[12px] text-ink-faint">{cameraName}</p>
          {cfg?.spatial === "camera" ? <p className="text-[13px] text-ink-muted">המדידה חלה על כל שדה הראייה. אין צורך לבחור אזור או קו.</p> : null}
          {cfg?.spatial === "zone" ? <p className="text-[13px] text-ink-muted">בחרו אזור קיים, או ציירו אזור חדש על הפריים.</p> : null}
          {cfg?.spatial === "line" ? <p className="text-[13px] text-ink-muted">בחרו קו קיים או ציירו קו חדש, בחרו כיוון, ואז אשרו את הקו.</p> : null}
          {cfg?.spatial === "optional_zone" || cfg?.spatial === "flexible" ? (
            <p className="text-[13px] text-ink-muted">אפשר למדוד את כל המצלמה, או לבחור אזור{cfg.spatial === "flexible" ? " או קו" : ""}.</p>
          ) : null}
          {cfg?.spatial === "zone" || cfg?.spatial === "optional_zone" || cfg?.spatial === "flexible" ? (
            <div className="space-y-1">
              {cfg.spatial !== "zone" ? (
                <button
                  type="button"
                  onClick={() => {
                    setZoneId(null);
                    setLineId(null);
                    setDirection(null);
                    setDrawingZone(false);
                    setChangingLine(false);
                  }}
                  className={`w-full rounded-[8px] px-3 py-2 text-right text-[13px] ${cameraWide ? "bg-[#1C2021] text-[#58C5A6]" : "bg-[#101213] text-ink"}`}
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
                    setDirection(null);
                    setDrawingZone(false);
                    setEditingZone(false);
                    setDraftPoints([]);
                    setChangingLine(false);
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
          {cfg?.spatial === "flexible" && !zoneId && !changingLine && !lineConfirmed ? (
            <button
              type="button"
              className="w-full rounded-[8px] bg-[#101213] px-3 py-2 text-right text-[13px] text-[#58C5A6]"
              onClick={() => {
                setZoneId(null);
                setChangingLine(true);
              }}
            >
              מדידה על קו
            </button>
          ) : null}
          {cfg?.spatial === "line" || (cfg?.spatial === "flexible" && (changingLine || lineConfirmed)) ? (
            <div className="space-y-2" data-testid="metric-line-setup">
              {lineConfirmed ? (
                <div className="rounded-[10px] bg-[#101213] px-3 py-3" data-testid="metric-line-summary">
                  <p className="text-[13px] text-ink">{selectedLine?.name ?? "קו נבחר"}</p>
                  <p className="mt-1 text-[12px] text-ink-faint">{directionLabel(metricType, direction)}</p>
                  {lineId && sharedLine(lineId) ? (
                    <p className="mt-1 text-[12px] text-ink-faint">הקו משותף. הגאומטריה לא תשתנה מכאן.</p>
                  ) : null}
                  <button type="button" className="mt-2 text-[12px] text-[#58C5A6]" onClick={() => setChangingLine(true)}>
                    שינוי הקו
                  </button>
                </div>
              ) : (
                <LineMetricSetup
                  mode={metricType === "entries" ? "entry" : metricType === "exits" ? "exit" : "crossing"}
                  cameraId={cameraId}
                  objectType={objectType ?? "person"}
                  contextTitle={cfg.label}
                  existingLines={localLines}
                  initialLineId={lineId}
                  initialDirection={direction}
                  embedded
                  confirmLabel="אישור הקו"
                  onComplete={(result) => {
                    setLineId(result.lineId);
                    setDirection(result.direction);
                    setZoneId(null);
                    setChangingLine(false);
                    if (result.created) setCreatedLineId(result.lineId);
                    setLocalLines((rows) => (rows.some((row) => row.id === result.line.id) ? rows : [...rows, result.line]));
                    onGeometryChanged?.();
                  }}
                />
              )}
            </div>
          ) : null}
        </section>
      ) : null}

      {step === 5 ? (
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
        </section>
      ) : null}

      {step === 6 ? (
        <section className="space-y-2" data-testid="metric-step-review">
          <h3 className="text-[15px] text-ink">סקירה ותצוגה</h3>
          <input className="w-full rounded-[8px] bg-[#1C2021] px-2 py-2 text-[13px] text-ink" value={name} placeholder={cfg?.label} onChange={(e) => setName(e.target.value)} />
          <p className="text-[13px] text-ink-muted">
            {cfg?.label} · {cameraName} · {alerts ? "התראות" : objectType ? OBJECT_TYPE_LABELS[objectType] : "—"} · {WINDOW_LABELS[windowId] ?? windowId}
            {needsThreshold ? ` · סף ${threshold}` : ""}
            {selectedZone ? ` · ${selectedZone.name}` : selectedLine ? ` · ${selectedLine.name} · ${directionLabel(metricType, direction)}` : " · כל הפריים"}
          </p>
          <p className="text-[13px] text-ink" data-testid="metric-preview">
            {preview ?? "בודק אם יש ערך אמיתי…"}
          </p>
          <label className="flex items-center gap-2 text-[13px] text-ink">
            <input type="checkbox" checked={showOnCanvas} onChange={(e) => setShowOnCanvas(e.target.checked)} />
            הצגה על הפריים
          </label>
        </section>
      ) : null}
        {error ? <p className="text-[12px] text-[#E5484D]">{error}</p> : null}
      </div>
      <div className="flex shrink-0 items-center justify-between gap-2 border-t border-[#303637] px-3 py-3">
        <button type="button" data-testid="metric-back" className="rounded-[8px] px-3 py-2 text-[13px] text-ink-muted" onClick={goBack}>
          {step === 1 ? "ביטול" : "חזרה"}
        </button>
        {step < 6 ? (
          <button type="button" data-testid="metric-next" className="rounded-[8px] bg-[#58C5A6] px-4 py-2 text-[13px] text-[#0B0D0E]" onClick={goNext}>
            המשך
          </button>
        ) : (
          <button type="button" data-testid="metric-save" disabled={saving} className="rounded-[8px] bg-[#58C5A6] px-4 py-2 text-[13px] text-[#0B0D0E]" onClick={() => void save()}>
            שמירה
          </button>
        )}
      </div>
    </div>
  );
}
