"use client";

import { useEffect, useRef, useState } from "react";
import { AlertEvidencePanel } from "@/components/control/AlertEvidencePanel";
import { ExperienceAlerts } from "@/components/experience/ExperienceAlerts";
import { MetricDetail } from "@/components/metrics/MetricDetail";
import { MetricStudio } from "@/components/metrics/MetricStudio";
import { RuleWizard } from "@/components/rules/wizard/RuleWizard";
import { RulesList } from "@/components/rules/RulesList";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { t } from "@/i18n/he";
import { api } from "@/lib/api";
import { type FeedSeverity } from "@/lib/live-intelligence";
import { availabilityLabel, formatMetricValue, unitLabel, WINDOW_LABELS, windowToPreset } from "@/lib/metric-display";
import type { MetricDefinition, MetricReading } from "@/lib/metric-wizard/types";
import type { EventItem, LiveStatus } from "@/lib/types";
import { loadAnalyticsWidgets, loadCanvasMetrics, saveAnalyticsWidgets, saveCanvasMetrics } from "@/lib/workspace-prefs";
import { useAuth } from "@/providers/AuthProvider";
import { useCatalog } from "@/providers/CatalogProvider";

type Tab = "alerts" | "rules" | "metrics" | "settings";
type Editor =
  | { kind: "rule"; mode: "create" | "edit"; ruleId?: string }
  | { kind: "metric"; mode: "create" | "edit"; metric?: MetricDefinition }
  | null;

type LiveDiag = LiveStatus & {
  execution_provider?: { model?: string; active_providers?: string[]; device?: string };
  last_infer_ms?: number | null;
  mean_infer_ms?: number | null;
};

const TABS: { id: Tab; label: string }[] = [
  { id: "alerts", label: "התראות" },
  { id: "rules", label: "חוקים" },
  { id: "metrics", label: "מדדים" },
  { id: "settings", label: "הגדרות" },
];

type Props = {
  cameraId: string;
  cameraName: string;
  events: EventItem[];
  severity: FeedSeverity;
  onSeverity: (severity: FeedSeverity) => void;
  hasMore: boolean;
  loadingMore: boolean;
  onLoadMore: () => void;
  onEditingChange: (editing: boolean) => void;
  onCanvasChange: () => void;
};

export function FocusContextPanel(props: Props) {
  const { token } = useAuth();
  const catalog = useCatalog();
  const [tab, setTab] = useState<Tab>("alerts");
  const [editor, setEditor] = useState<Editor>(null);
  const [evidenceId, setEvidenceId] = useState<string | null>(null);
  const [pending, setPending] = useState<Tab | "close" | null>(null);
  const [deleteRuleId, setDeleteRuleId] = useState<string | null>(null);
  const [deleteMetricId, setDeleteMetricId] = useState<string | null>(null);
  const [togglingId, setTogglingId] = useState<string | null>(null);
  const [metrics, setMetrics] = useState<MetricDefinition[]>([]);
  const [readings, setReadings] = useState<Record<string, MetricReading>>({});
  const [rowWindows, setRowWindows] = useState<Record<string, string>>({});
  const rowWindowsRef = useRef<Record<string, string>>({});
  const [detailId, setDetailId] = useState<string | null>(null);
  const [canvasOrder, setCanvasOrder] = useState<string[] | null>(null);
  const [diag, setDiag] = useState<LiveDiag | null>(null);

  useEffect(() => {
    props.onEditingChange(editor !== null);
    // The callback identity changes with the parent render; only the editor matters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editor]);

  useEffect(() => {
    setEditor(null);
    setEvidenceId(null);
    setDetailId(null);
    setTab("alerts");
    setRowWindows({});
    rowWindowsRef.current = {};
  }, [props.cameraId]);

  useEffect(() => {
    if (!token || tab !== "metrics") return;
    let active = true;
    api.metricDefinitions.list(token, props.cameraId).then((rows) => {
      if (active) setMetrics(rows);
    }).catch(() => {
      if (active) setMetrics([]);
    });
    api.metricPreferences.get(token, props.cameraId).then((prefs) => {
      if (!active) return;
      const visible = prefs.items
        .filter((item) => item.visible_on_canvas)
        .sort((a, b) => a.display_order - b.display_order)
        .map((item) => item.metric_definition_id)
        .slice(0, 5);
      if (prefs.items.length > 0) {
        setCanvasOrder(visible);
        saveCanvasMetrics(props.cameraId, visible);
      }
    }).catch(() => undefined);
    return () => {
      active = false;
    };
  }, [token, tab, props.cameraId, editor]);

  useEffect(() => {
    if (!token || tab !== "metrics") return;
    let active = true;
    const load = () => {
      api.metrics.readings(token, props.cameraId).then((payload) => {
        if (!active) return;
        const next: Record<string, MetricReading> = {};
        for (const item of payload.items) {
          if (item.definition_id) next[item.definition_id] = item;
        }
        setReadings(next);
        const overrides = Object.entries(rowWindowsRef.current);
        if (overrides.length === 0) return;
        void Promise.all(
          overrides.map(async ([id, windowId]) => {
            const row = await api.metrics.reading(token, id, windowId).catch(() => null);
            return [id, row] as const;
          }),
        ).then((rows) => {
          if (!active) return;
          setReadings((prev) => {
            const merged = { ...prev };
            for (const [id, row] of rows) {
              if (row) merged[id] = row;
            }
            return merged;
          });
        });
      }).catch(() => {
        if (active) setReadings({});
      });
    };
    load();
    const timer = window.setInterval(load, 5_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [token, tab, props.cameraId]);

  useEffect(() => {
    if (!token || tab !== "settings") return;
    let active = true;
    const load = () => {
      api.cameras.liveStatus(token, props.cameraId).then((row) => {
        if (active) setDiag(row as LiveDiag);
      }).catch(() => {
        if (active) setDiag(null);
      });
    };
    load();
    const timer = window.setInterval(load, 8000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [token, tab, props.cameraId]);

  const rules = catalog.rulesForCamera(props.cameraId);
  const zones = catalog.zonesForCamera(props.cameraId);
  const lines = catalog.linesForCamera(props.cameraId);

  function requestTab(next: Tab) {
    if (editor) {
      setPending(next);
      return;
    }
    setTab(next);
  }

  function closeEditor() {
    setEditor(null);
    setPending(null);
  }

  async function toggleRule(ruleId: string, enabled: boolean) {
    if (!token) return;
    setTogglingId(ruleId);
    try {
      await api.rules.update(token, ruleId, { enabled });
      await catalog.refresh();
    } finally {
      setTogglingId(null);
    }
  }

  async function removeRule() {
    if (!token || !deleteRuleId) return;
    await api.rules.delete(token, deleteRuleId);
    setDeleteRuleId(null);
    await catalog.refresh();
  }

  function canvasIds(): string[] {
    if (canvasOrder) return canvasOrder;
    const enabled = metrics.filter((item) => item.enabled).map((item) => item.id);
    return loadCanvasMetrics(props.cameraId) ?? enabled.slice(0, 5);
  }

  function toggleCanvas(id: string) {
    const current = canvasIds();
    const next = current.includes(id) ? current.filter((item) => item !== id) : current.length >= 5 ? current : [...current, id];
    saveCanvasMetrics(props.cameraId, next);
    setCanvasOrder(next);
    if (token) {
      const items = metrics.map((metric, index) => ({
        metric_definition_id: metric.id,
        window_id: String(metric.params?.window ?? "last_15m"),
        visible_on_canvas: next.includes(metric.id),
        display_order: next.includes(metric.id) ? next.indexOf(metric.id) : index + 10,
        chart_type: "kpi",
      }));
      void api.metricPreferences.put(token, props.cameraId, items);
    }
    props.onCanvasChange();
  }

  function setWindow(id: string, windowId: "15m" | "1h" | "24h" | "today") {
    const preset = windowToPreset(windowId);
    const next = { ...rowWindowsRef.current, [id]: preset };
    rowWindowsRef.current = next;
    setRowWindows(next);
    const widgets = loadAnalyticsWidgets().filter((item) => item.id !== id);
    widgets.push({ id, cameraId: props.cameraId, size: "compact", windowId: windowId === "today" ? "24h" : windowId });
    saveAnalyticsWidgets(widgets);
    if (token) {
      void api.metrics.reading(token, id, preset).then((row) => {
        setReadings((prev) => ({ ...prev, [id]: row }));
      }).catch(() => undefined);
    }
    props.onCanvasChange();
  }

  return (
    <aside className="flex h-full min-h-0 w-[clamp(391px,27.6vw,460px)] shrink-0 flex-col py-3 pe-3" data-testid="focus-context">
      <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-[12px] bg-[#141718]/80" dir="rtl">
        {editor?.kind === "rule" ? (
          <div className="min-h-0 flex-1 overflow-y-auto p-3">
            <RuleWizard
              mode={editor.mode}
              ruleId={editor.ruleId}
              presetCameraId={props.cameraId}
              embedded
              onExit={closeEditor}
              onSaved={() => {
                void catalog.refresh();
                closeEditor();
              }}
            />
          </div>
        ) : editor?.kind === "metric" ? (
          <div className="min-h-0 flex-1 overflow-hidden">
            <MetricStudio
              cameraId={props.cameraId}
              cameraName={props.cameraName}
              initial={editor.metric ?? null}
              zones={zones}
              lines={lines}
              metrics={metrics}
              rules={rules}
              onCancel={closeEditor}
              onGeometryChanged={() => {
                void catalog.refresh();
              }}
              onSaved={() => {
                setEditor(null);
                props.onCanvasChange();
                void catalog.refresh();
              }}
            />
          </div>
        ) : (
          <>
            <div className="flex shrink-0 gap-1 border-b border-[#303637] px-2 pt-2" role="tablist" data-testid="focus-tabs">
              {TABS.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  role="tab"
                  aria-selected={tab === item.id}
                  data-testid={`focus-tab-${item.id}`}
                  onClick={() => requestTab(item.id)}
                  className={`rounded-t-[8px] px-3 py-2 text-[13px] transition-colors duration-200 ${tab === item.id ? "bg-[#1C2021] text-[#58C5A6]" : "text-ink-faint hover:text-ink"}`}
                >
                  {item.label}
                </button>
              ))}
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto">
              {tab === "alerts" ? (
                evidenceId ? (
                  <AlertEvidencePanel eventId={evidenceId} onBack={() => setEvidenceId(null)} onOpenLive={() => setEvidenceId(null)} />
                ) : (
                  <ExperienceAlerts
                    events={props.events}
                    cameraName={() => props.cameraName}
                    severity={props.severity}
                    onSeverity={props.onSeverity}
                    onOpen={setEvidenceId}
                    hasMore={props.hasMore}
                    loadingMore={props.loadingMore}
                    onLoadMore={props.onLoadMore}
                    focusCamera={{ id: props.cameraId, name: props.cameraName }}
                    onlyCamera
                  />
                )
              ) : null}
              {tab === "rules" ? (
                <div className="p-3">
                  <RulesList
                    rules={rules}
                    names={catalog.ruleNames}
                    createLabel="יצירת חוק חדש"
                    onCreate={() => setEditor({ kind: "rule", mode: "create" })}
                    onOpen={(ruleId) => setEditor({ kind: "rule", mode: "edit", ruleId })}
                    onEdit={(ruleId) => setEditor({ kind: "rule", mode: "edit", ruleId })}
                    onToggle={(ruleId, enabled) => void toggleRule(ruleId, enabled)}
                    onDelete={setDeleteRuleId}
                    togglingId={togglingId}
                  />
                </div>
              ) : null}
              {tab === "metrics" ? (
                detailId && metrics.find((metric) => metric.id === detailId) ? (
                  <MetricDetail
                    metric={metrics.find((metric) => metric.id === detailId)!}
                    place={
                      metrics.find((metric) => metric.id === detailId)?.zone_id
                        ? zones.find((zone) => zone.id === metrics.find((metric) => metric.id === detailId)?.zone_id)?.name ?? "אזור"
                        : metrics.find((metric) => metric.id === detailId)?.line_id
                          ? lines.find((line) => line.id === metrics.find((metric) => metric.id === detailId)?.line_id)?.name ?? "קו"
                          : "כל הפריים"
                    }
                    onClose={() => setDetailId(null)}
                    onEdit={() => {
                      const metric = metrics.find((item) => item.id === detailId);
                      if (metric) setEditor({ kind: "metric", mode: "edit", metric });
                    }}
                  />
                ) : (
                  <MetricsTab
                    metrics={metrics}
                    readings={readings}
                    zones={zones}
                    lines={lines}
                    shown={canvasIds()}
                    rowWindows={rowWindows}
                    onCreate={() => setEditor({ kind: "metric", mode: "create" })}
                    onOpen={(metric) => setDetailId(metric.id)}
                    onEdit={(metric) => setEditor({ kind: "metric", mode: "edit", metric })}
                    onToggleCanvas={toggleCanvas}
                    onWindow={setWindow}
                    onDelete={setDeleteMetricId}
                  />
                )
              ) : null}
              {tab === "settings" ? <SettingsTab name={props.cameraName} diag={diag} /> : null}
            </div>
          </>
        )}
      </div>
      <ConfirmDialog
        open={deleteRuleId !== null}
        title="מחיקת חוק"
        description="החוק יוסר מהמצלמה הזו."
        confirmLabel={t("delete")}
        onCancel={() => setDeleteRuleId(null)}
        onConfirm={() => void removeRule()}
      />
      <ConfirmDialog
        open={deleteMetricId !== null}
        title="מחיקת מדד"
        description="המדד יוסר. החישוב שלו ייעצר."
        confirmLabel={t("delete")}
        onCancel={() => setDeleteMetricId(null)}
        onConfirm={() => {
          if (!token || !deleteMetricId) return;
          void api.metricDefinitions.delete(token, deleteMetricId).then(() => {
            setMetrics((rows) => rows.filter((row) => row.id !== deleteMetricId));
            setDeleteMetricId(null);
            props.onCanvasChange();
          });
        }}
      />
      <ConfirmDialog
        open={pending !== null}
        title="לצאת בלי לשמור?"
        description="הטיוטה תבוטל. חוקים ומדדים פעילים לא ישתנו."
        confirmLabel="יציאה"
        onCancel={() => setPending(null)}
        onConfirm={() => {
          const next = pending;
          setEditor(null);
          setPending(null);
          if (next && next !== "close") setTab(next);
        }}
      />
    </aside>
  );
}

function MetricsTab({
  metrics,
  readings,
  zones,
  lines,
  shown,
  rowWindows,
  onCreate,
  onOpen,
  onEdit,
  onToggleCanvas,
  onWindow,
  onDelete,
}: {
  metrics: MetricDefinition[];
  readings: Record<string, MetricReading>;
  zones: { id: string; name: string }[];
  lines: { id: string; name: string }[];
  shown: string[];
  rowWindows: Record<string, string>;
  onCreate: () => void;
  onOpen: (metric: MetricDefinition) => void;
  onEdit: (metric: MetricDefinition) => void;
  onToggleCanvas: (id: string) => void;
  onWindow: (id: string, windowId: "15m" | "1h" | "24h" | "today") => void;
  onDelete: (id: string) => void;
}) {
  return (
    <div className="space-y-3 p-3" data-testid="focus-metrics">
      <button type="button" data-testid="metric-create" onClick={onCreate} className="w-full rounded-[8px] bg-[#58C5A6] px-3 py-2 text-[13px] font-medium text-[#0B0D0E]">
        הגדרת מדד חדש
      </button>
      <p className="text-[12px] text-ink-faint">לחצו על מדד כדי לראות פירוט. חלון הזמן משנה רק את התצוגה.</p>
      {metrics.length === 0 ? <p className="text-[13px] text-ink-faint">אין מדדים שמורים למצלמה הזו. התחילו בהגדרת מדד חדש.</p> : null}
      <ul className="space-y-3">
        {metrics.map((metric) => {
          const place = metric.zone_id ? zones.find((zone) => zone.id === metric.zone_id)?.name : metric.line_id ? lines.find((line) => line.id === metric.line_id)?.name : "כל הפריים";
          const direction =
            metric.direction === "any"
              ? "שני הכיוונים"
              : metric.metric_type === "entries"
                ? "כיוון כניסה"
                : metric.metric_type === "exits"
                  ? "כיוון יציאה"
                  : metric.direction === "a_to_b"
                    ? "כיוון א"
                    : metric.direction === "b_to_a"
                      ? "כיוון ב"
                      : null;
          const reading = readings[metric.id];
          const missing = !reading || reading.value == null;
          const windowId = rowWindows[metric.id] ?? String(metric.params?.window ?? reading?.window ?? "last_15m");
          const selectValue = windowId === "last_1h" || windowId === "1h" ? "1h" : windowId === "last_24h" || windowId === "24h" ? "24h" : windowId === "today" ? "today" : "15m";
          const trend = reading?.series?.map((point) => point.value).filter((value): value is number => value != null) ?? [];
          return (
            <li key={metric.id} className="rounded-[10px] bg-[#101213] px-3 py-3" data-testid="metric-row">
              <button type="button" className="w-full text-right" onClick={() => onOpen(metric)}>
                <p className="text-[13px] text-ink">{metric.name}</p>
                <p className={`mt-1 text-[32px] font-semibold tabular-nums leading-none ${missing ? "text-ink-faint" : "text-ink"}`} data-testid="metric-value">
                  {formatMetricValue(reading)}
                </p>
                <p className="mt-1 text-[12px] text-ink-faint">
                  {unitLabel(reading?.unit ?? "")} · {WINDOW_LABELS[windowId] ?? windowId} · {place ?? "—"}
                  {direction ? ` · ${direction}` : ""} · {availabilityLabel(reading)}
                  {trend.length > 1 ? " · מגמה" : ""}
                </p>
              </button>
              <div className="mt-3 flex flex-wrap items-center gap-2 text-[12px]">
                <label className="flex items-center gap-1 text-ink-faint">
                  חלון
                  <select
                    aria-label="חלון זמן"
                    className="rounded-[6px] bg-[#1C2021] px-2 py-1 text-ink"
                    value={selectValue}
                    onChange={(event) => onWindow(metric.id, event.target.value as "15m" | "1h" | "24h" | "today")}
                  >
                    <option value="15m">15 דק׳</option>
                    <option value="1h">שעה</option>
                    <option value="today">היום</option>
                    <option value="24h">24 שעות</option>
                  </select>
                </label>
                <button type="button" onClick={() => onToggleCanvas(metric.id)} className="text-ink-muted">
                  {shown.includes(metric.id) ? "הסתרה מהפריים" : "הצגה על הפריים"}
                </button>
                <button type="button" onClick={() => onEdit(metric)} className="text-ink-muted">{t("edit")}</button>
                <button type="button" onClick={() => onDelete(metric.id)} className="text-[#E5484D]">{t("delete")}</button>
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function SettingsTab({ name, diag }: { name: string; diag: LiveDiag | null }) {
  const age = diag?.frame_age_sec;
  const fresh = age != null && age >= 0 && age < 4;
  const provider = diag?.execution_provider;
  return (
    <div className="space-y-4 p-3 text-[13px]" data-testid="focus-settings" dir="rtl">
      <section className="space-y-1">
        <h3 className="text-[12px] text-ink-faint">מקור וידאו</h3>
        <Row label="מצלמה" value={name} />
        <Row label="חיבור" value={diag ? connectionHe(diag.connection_state) : "—"} />
        <Row label="רזולוציה" value={diag?.stream ? `${diag.stream.width}×${diag.stream.height}` : "—"} />
        <Row label="FPS שהתקבל" value={diag?.received_fps != null ? diag.received_fps.toFixed(1) : "—"} />
        <Row label="פריים אחרון" value={fresh ? "עדכני" : age == null ? "אין" : "לא עדכני"} />
        <Row label="גיל הפריים" value={age == null ? "—" : `${age.toFixed(1)} שנ׳`} />
      </section>
      <section className="space-y-1">
        <h3 className="text-[12px] text-ink-faint">ניתוח AI</h3>
        <Row label="ניתוח" value={diag?.running ? "פעיל" : "לא פעיל"} />
        <Row label="מודל" value={provider?.model ?? "—"} />
        <Row label="מנוע" value={provider?.active_providers?.[0] ?? "—"} />
        <Row label="FPS זיהוי" value={diag?.detection_fps_actual != null ? diag.detection_fps_actual.toFixed(1) : "—"} />
        <Row label="השהיית היסק" value={diag?.last_infer_ms != null ? `${Math.round(diag.last_infer_ms)} מ״ש` : "—"} />
      </section>
      {diag?.last_error?.message_he ? <p className="text-[12px] text-[#EAA044]">{diag.last_error.message_he}</p> : null}
    </div>
  );
}

function connectionHe(state: string): string {
  if (state === "online") return "מחובר";
  if (state === "connecting") return "מתחבר";
  if (state === "reconnecting") return "מתחבר מחדש";
  if (state === "disabled") return "מושבת";
  if (state === "error") return "שגיאה";
  return "לא מחובר";
}

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <dt className="text-ink-faint">{label}</dt>
      <dd className="truncate text-ink">{value}</dd>
    </div>
  );
}
