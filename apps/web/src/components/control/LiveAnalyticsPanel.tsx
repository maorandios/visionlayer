"use client";

import { ChevronDown, MoreHorizontal } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { t } from "@/i18n/he";
import { api } from "@/lib/api";
import {
  filtersForDefinition,
  valueFromSummary,
  engineMetricType,
} from "@/lib/activity-from-definitions";
import { alertWindowMs, type AlertWindowId } from "@/lib/live-intelligence";
import type { MetricDefinition } from "@/lib/metric-wizard/types";
import { metricTypeConfig } from "@/lib/vision-capabilities";
import type { MetricType, MetricsTimeseries } from "@/lib/types";
import {
  loadAnalyticsWidgets,
  saveAnalyticsWidgets,
  type AnalyticsWidgetPref,
} from "@/lib/workspace-prefs";
import { opsHref } from "@/components/operations/ops-url";
import { useAuth } from "@/providers/AuthProvider";

type Props = {
  cameraIds: string[];
  cameraName: (id: string) => string;
  variant?: "default" | "experience";
  collapsed?: boolean;
  onToggleCollapsed?: () => void;
  /** False when the metric's camera is disabled, so the value is historical. */
  cameraEnabled?: (id: string) => boolean;
  /** When set, only this camera's saved definitions are shown. */
  scopedCameraId?: string;
  /** False when that camera has no current frame, so a live occupancy value is stale. */
  cameraFresh?: (id: string) => boolean;
};

type WidgetValue = {
  value: string;
  unit?: string;
  updatedAt: string | null;
  trend?: number[];
  unavailable?: boolean;
};

function Spark({ points }: { points: number[] }) {
  const max = Math.max(...points, 1);
  const w = 88;
  const h = 22;
  const step = points.length > 1 ? w / (points.length - 1) : w;
  const d = points
    .map((value, index) => {
      const x = index * step;
      const y = h - (value / max) * (h - 2) - 1;
      return `${index === 0 ? "M" : "L"}${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  return (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} className="text-accent" aria-hidden>
      <path d={d} fill="none" stroke="currentColor" strokeWidth="1.5" />
    </svg>
  );
}

const COUNTER_TYPES = new Set(["entries", "exits", "line_crossings", "objects_observed"]);

export function LiveAnalyticsPanel({
  cameraIds,
  cameraName,
  variant = "default",
  collapsed = false,
  onToggleCollapsed,
  cameraEnabled,
  scopedCameraId,
  cameraFresh,
}: Props) {
  const experience = variant === "experience";
  const { token } = useAuth();
  const [definitions, setDefinitions] = useState<MetricDefinition[]>([]);
  const [widgets, setWidgets] = useState<AnalyticsWidgetPref[]>([]);
  const [values, setValues] = useState<Record<string, WidgetValue>>({});
  const [picker, setPicker] = useState(false);
  const [menuId, setMenuId] = useState<string | null>(null);
  const [ready, setReady] = useState(false);
  const [scene, setScene] = useState<{
    people: number | null;
    vehicles: number | null;
    entries: number | null;
    crossings: number | null;
    objects: number | null;
  } | null>(null);

  useEffect(() => {
    setWidgets(loadAnalyticsWidgets());
  }, []);

  const cameraKey = cameraIds.join(",");

  useEffect(() => {
    if (!token || !cameraKey) {
      setDefinitions([]);
      setReady(true);
      return;
    }
    let cancelled = false;
    (async () => {
      const lists = await Promise.all(
        cameraKey.split(",").map((id) => api.metricDefinitions.list(token, id).catch(() => [] as MetricDefinition[])),
      );
      if (!cancelled) {
        setDefinitions(lists.flat());
        setReady(true);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [token, cameraKey]);

  const persist = (next: AnalyticsWidgetPref[]) => {
    setWidgets(next);
    saveAnalyticsWidgets(next);
  };

  const displayWidgets = useMemo(() => {
    if (scopedCameraId) {
      const saved = new Map(widgets.map((widget) => [widget.id, widget]));
      return definitions
        .filter((def) => def.enabled && def.camera_id === scopedCameraId)
        .map((def) => saved.get(def.id) ?? { id: def.id, cameraId: def.camera_id, size: "compact" as const, windowId: "15m" as const });
    }
    if (!experience) return widgets;
    const enabledDefs = definitions.filter((def) => def.enabled);
    const saved = new Map(widgets.map((widget) => [widget.id, widget]));
    if (widgets.length >= 3) return widgets.slice(0, 5);
    const filled: AnalyticsWidgetPref[] = [];
    for (const def of enabledDefs) {
      if (filled.length >= 5) break;
      filled.push(saved.get(def.id) ?? { id: def.id, cameraId: def.camera_id, size: "compact", windowId: "15m" });
    }
    return filled.length > 0 ? filled : widgets.slice(0, 5);
  }, [experience, widgets, definitions, scopedCameraId]);

  const refresh = useCallback(async () => {
    if (!token || displayWidgets.length === 0) return;
    const byId = new Map(definitions.map((def) => [def.id, def]));
    const now = Date.now();
    const next: Record<string, WidgetValue> = {};
    await Promise.all(
      displayWidgets.map(async (widget) => {
        const def = byId.get(widget.id);
        if (!def) {
          next[widget.id] = { value: "—", updatedAt: null, unavailable: true };
          return;
        }
        const from = new Date(now - alertWindowMs(widget.windowId)).toISOString();
        const filters = {
          scope: "production" as const,
          camera_id: def.camera_id,
          ...(def.metric_type === "occupancy_current"
            ? {}
            : { from, to: new Date(now).toISOString() }),
          ...filtersForDefinition(def),
        };
        try {
          const summary = await api.metrics.summary(token, filters);
          const shown = valueFromSummary(def, summary);
          let trend: number[] | undefined;
          if (COUNTER_TYPES.has(def.metric_type)) {
            const series: MetricsTimeseries | null = await api.metrics
              .timeseries(token, engineMetricType(def) as MetricType, "hour", filters)
              .catch(() => null);
            const points = series?.points?.map((point) => point.value) ?? [];
            if (points.length > 1) trend = points;
          }
          const unit = metricTypeConfig(def.metric_type).label;
          next[widget.id] = {
            value: shown.value,
            unit,
            updatedAt: new Date(now).toISOString(),
            trend,
          };
        } catch {
          next[widget.id] = { value: "—", updatedAt: null, unavailable: true };
        }
      }),
    );
    setValues(next);
  }, [token, displayWidgets, definitions]);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 20_000);
    return () => window.clearInterval(timer);
  }, [refresh]);

  useEffect(() => {
    if (!token || !scopedCameraId || !ready || displayWidgets.length > 0) {
      setScene(null);
      return;
    }
    let stop = false;
    const load = async () => {
      const now = Date.now();
      const from = new Date(now - alertWindowMs("15m")).toISOString();
      const [summary, diag] = await Promise.all([
        api.metrics
          .summary(token, {
            scope: "production",
            camera_id: scopedCameraId,
            from,
            to: new Date(now).toISOString(),
          })
          .catch(() => null),
        api.cameras.liveSpatialDiagnostics(token, scopedCameraId).catch(() => null),
      ]);
      if (stop) return;
      let people: number | null = null;
      let vehicles: number | null = null;
      if (diag) {
        people = 0;
        vehicles = 0;
        const vehicleClasses = new Set(["car", "truck", "bus", "motorcycle", "bicycle"]);
        for (const track of diag.tracks ?? []) {
          const family = String(track.object_family || "").toUpperCase();
          const cls = String(track.class || "").toLowerCase();
          if (family === "PERSON" || cls === "person") people += 1;
          else if (family === "VEHICLE" || vehicleClasses.has(cls)) vehicles += 1;
        }
      }
      setScene({
        people,
        vehicles,
        entries: summary ? summary.totals.zone_entries : null,
        crossings: summary ? summary.totals.line_crossings : null,
        objects: summary ? summary.totals.unique_objects : null,
      });
    };
    void load();
    const timer = window.setInterval(() => void load(), 8000);
    return () => {
      stop = true;
      window.clearInterval(timer);
    };
  }, [token, scopedCameraId, ready, displayWidgets.length]);

  const available = useMemo(
    () => definitions.filter((def) => def.enabled && !widgets.some((widget) => widget.id === def.id)),
    [definitions, widgets],
  );

  const configureHref = cameraIds[0] ? opsHref(cameraIds[0], "activity") : "/cameras";

  if (scopedCameraId) {
    if (!ready) return null;
    const frameClass = "x2-analytics flex h-[128px] min-w-0 flex-col";
    if (displayWidgets.length === 0) {
      const historical = cameraEnabled?.(scopedCameraId) === false;
      const cards: { key: string; title: string; value: number | null; note: string }[] = [
        { key: "people", title: t("x2PeopleNow"), value: scene?.people ?? null, note: scene?.people == null ? t("x2MetricMissing") : t("x2Now") },
        { key: "vehicles", title: t("x2VehiclesNow"), value: scene?.vehicles ?? null, note: scene?.vehicles == null ? t("x2MetricMissing") : t("x2Now") },
        {
          key: "entries",
          title: t("x2ZoneEntries"),
          value: scene?.entries ?? null,
          note: scene?.entries == null ? t("x2MetricMissing") : historical ? t("x2HistoricalMetric") : `${t("liWindow15")} · ${t("x2MetricFresh")}`,
        },
        {
          key: "crossings",
          title: t("x2LineCrossings"),
          value: scene?.crossings ?? null,
          note: scene?.crossings == null ? t("x2MetricMissing") : historical ? t("x2HistoricalMetric") : `${t("liWindow15")} · ${t("x2MetricFresh")}`,
        },
        {
          key: "objects",
          title: t("x2UniqueObjects"),
          value: scene?.objects ?? null,
          note: scene?.objects == null ? t("x2MetricMissing") : historical ? t("x2HistoricalMetric") : `${t("liWindow15")} · ${t("x2MetricFresh")}`,
        },
      ];
      return (
        <section className={frameClass} data-testid="live-analytics" data-camera-id={scopedCameraId} dir="rtl">
          <ul className="flex h-full min-w-0 gap-3 overflow-x-auto">
            {cards.map((card) => (
              <li
                key={card.key}
                data-testid="analytics-widget"
                className="flex min-w-[160px] flex-1 flex-col justify-center rounded-[12px] bg-[#141718]/92 px-4"
              >
                <p className="truncate text-[13px] text-ink-muted">{card.title}</p>
                <p className={`mt-1 text-[32px] font-semibold tabular-nums leading-none ${card.value == null ? "text-ink-faint" : "text-ink"}`}>
                  {card.value == null ? "—" : card.value}
                </p>
                <p className={`mt-1.5 truncate text-[12px] ${historical && card.key !== "people" && card.key !== "vehicles" ? "text-[#EAA044]" : "text-ink-faint"}`}>
                  {card.note}
                </p>
              </li>
            ))}
          </ul>
        </section>
      );
    }
    return (
      <section
        className={frameClass}
        data-testid="live-analytics"
        data-camera-id={scopedCameraId}
        dir="rtl"
      >
        <ul className="flex h-full min-w-0 gap-3 overflow-x-auto">
          {displayWidgets.map((widget) => {
            const def = definitions.find((item) => item.id === widget.id);
            const shown = values[widget.id];
            const windowLabel =
              widget.windowId === "1h" ? t("liWindow1h") : widget.windowId === "24h" ? t("liWindow24h") : t("liWindow15");
            const historical = def ? cameraEnabled?.(def.camera_id) === false : false;
            const fresh = def ? cameraFresh?.(def.camera_id) !== false : false;
            const missing = !shown || shown.unavailable;
            const stale = Boolean(def && def.metric_type === "occupancy_current" && !historical && !fresh);
            const note = missing
              ? t("x2MetricMissing")
              : historical
                ? t("x2HistoricalMetric")
                : stale
                  ? t("x2MetricStale")
                  : def?.metric_type === "occupancy_current"
                    ? `${t("x2Now")} · ${t("x2MetricFresh")}`
                    : `${windowLabel} · ${t("x2MetricFresh")}`;
            return (
              <li
                key={widget.id}
                data-testid="analytics-widget"
                className="relative flex min-w-[190px] flex-1 flex-col justify-center rounded-[12px] bg-[#141718]/85 px-4"
              >
                <div className="flex items-start justify-between gap-2">
                  <p className="truncate text-[13px] text-ink-muted">{def?.name ?? t("liMetricUnavailable")}</p>
                  <button
                    type="button"
                    aria-label={t("x2WidgetMenu")}
                    aria-expanded={menuId === widget.id}
                    onClick={() => setMenuId((current) => (current === widget.id ? null : widget.id))}
                    className="rounded-md p-1 text-ink-faint hover:text-ink"
                  >
                    <MoreHorizontal className="h-4 w-4" aria-hidden />
                  </button>
                </div>
                {menuId === widget.id ? (
                  <div className="absolute end-3 top-9 z-10 min-w-[9rem] rounded-[10px] bg-[#1C2021] py-1 text-[12px] shadow-lg" role="menu">
                    {(["15m", "1h", "24h"] as AlertWindowId[]).map((id) => (
                      <button
                        key={id}
                        type="button"
                        className={`block w-full px-3 py-1.5 text-start hover:bg-white/5 ${widget.windowId === id ? "text-accent" : "text-ink"}`}
                        onClick={() => {
                          const next = widgets.some((item) => item.id === widget.id)
                            ? widgets.map((item) => (item.id === widget.id ? { ...item, windowId: id } : item))
                            : [...widgets, { ...widget, windowId: id }];
                          persist(next);
                          setMenuId(null);
                        }}
                      >
                        {id === "15m" ? t("liWindow15") : id === "1h" ? t("liWindow1h") : t("liWindow24h")}
                      </button>
                    ))}
                  </div>
                ) : null}
                <p className={`mt-1 text-[32px] font-semibold tabular-nums leading-none ${missing ? "text-ink-faint" : "text-ink"}`}>
                  {missing ? "—" : shown.value}
                </p>
                <div className="mt-1.5 flex items-end justify-between gap-3">
                  <p className={`truncate text-[12px] ${historical || stale ? "text-[#EAA044]" : "text-ink-faint"}`}>{note}</p>
                  {shown?.trend ? <Spark points={shown.trend} /> : null}
                </div>
              </li>
            );
          })}
        </ul>
      </section>
    );
  }

  if (experience) {
    return (
      <section className="flex h-full min-h-0 flex-col" data-testid="live-analytics" dir="rtl">
        <div className="flex items-center gap-3 px-1">
          <span className="text-[13px] font-medium text-ink">{t("x2Analytics")}</span>
          <button
            type="button"
            data-testid="analytics-add"
            onClick={() => setPicker((open) => !open)}
            className="text-[12px] text-ink-muted hover:text-ink"
          >
            {t("liAddMetric")}
          </button>
          {onToggleCollapsed ? (
            <button
              type="button"
              className="ms-auto inline-flex items-center gap-1 text-[12px] text-ink-muted hover:text-ink"
              aria-expanded={!collapsed}
              onClick={onToggleCollapsed}
            >
              <ChevronDown className={`h-3.5 w-3.5 transition ${collapsed ? "" : "rotate-180"}`} aria-hidden />
              {collapsed ? t("x2ExpandAnalytics") : t("x2CollapseAnalytics")}
            </button>
          ) : null}
        </div>
        {collapsed ? null : (
          <div className="mt-2 min-h-0 flex-1">
            {picker ? (
              <div className="mb-2 rounded-[10px] bg-[#141718] px-3 py-2" data-testid="analytics-picker">
                {available.length === 0 ? (
                  <p className="text-[13px] text-ink-muted">
                    {definitions.length === 0 ? t("liNoMetrics") : t("liAddMetric")}
                    {" · "}
                    <Link href={configureHref} className="text-accent hover:underline">
                      {t("liConfigureMetric")}
                    </Link>
                  </p>
                ) : (
                  <ul className="flex max-h-24 flex-col gap-1 overflow-y-auto">
                    {available.map((def) => (
                      <li key={def.id}>
                        <button
                          type="button"
                          className="flex w-full items-center justify-between gap-2 rounded-md px-1.5 py-1 text-start text-[13px] text-ink hover:bg-white/5"
                          onClick={() => {
                            persist([
                              ...displayWidgets,
                              { id: def.id, cameraId: def.camera_id, size: "compact", windowId: "15m" },
                            ]);
                            setPicker(false);
                          }}
                        >
                          <span className="truncate">{def.name}</span>
                          <span className="shrink-0 text-[12px] text-ink-faint">{cameraName(def.camera_id)}</span>
                        </button>
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ) : null}
            {!ready ? null : displayWidgets.length === 0 ? (
              <p className="px-1 py-3 text-[13px] text-ink-muted" data-testid="analytics-empty">
                {definitions.length === 0 ? t("liNoMetrics") : t("liAddMetric")}
                {" · "}
                <Link href={configureHref} className="text-accent hover:underline">
                  {t("liConfigureMetric")}
                </Link>
              </p>
            ) : (
              <ul className="flex h-full gap-3 overflow-x-auto">
                {displayWidgets.map((widget) => {
                  const def = definitions.find((item) => item.id === widget.id);
                  const shown = values[widget.id];
                  const windowLabel =
                    widget.windowId === "1h" ? t("liWindow1h") : widget.windowId === "24h" ? t("liWindow24h") : t("liWindow15");
                  const historical = def ? cameraEnabled?.(def.camera_id) === false : false;
                  return (
                    <li
                      key={widget.id}
                      data-testid="analytics-widget"
                      className="relative flex min-w-[200px] flex-1 flex-col justify-center rounded-[12px] bg-[#141718]/85 px-4 py-2"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <p className="truncate text-[13px] text-ink-muted">{def?.name ?? t("liMetricUnavailable")}</p>
                        <button
                          type="button"
                          aria-label={t("x2WidgetMenu")}
                          aria-expanded={menuId === widget.id}
                          onClick={() => setMenuId((current) => (current === widget.id ? null : widget.id))}
                          className="rounded-md p-1 text-ink-faint hover:text-ink"
                        >
                          <MoreHorizontal className="h-4 w-4" aria-hidden />
                        </button>
                      </div>
                      {menuId === widget.id ? (
                        <div className="absolute end-3 top-9 z-10 min-w-[9rem] rounded-[10px] bg-[#1C2021] py-1 text-[12px] shadow-lg" role="menu">
                          {(["15m", "1h", "24h"] as AlertWindowId[]).map((id) => (
                            <button
                              key={id}
                              type="button"
                              className={`block w-full px-3 py-1.5 text-start hover:bg-white/5 ${widget.windowId === id ? "text-accent" : "text-ink"}`}
                              onClick={() => {
                                persist(displayWidgets.map((item) => (item.id === widget.id ? { ...item, windowId: id } : item)));
                                setMenuId(null);
                              }}
                            >
                              {id === "15m" ? t("liWindow15") : id === "1h" ? t("liWindow1h") : t("liWindow24h")}
                            </button>
                          ))}
                          <button
                            type="button"
                            data-testid="analytics-remove"
                            className="block w-full px-3 py-1.5 text-start text-ink-muted hover:bg-white/5"
                            onClick={() => {
                              persist(displayWidgets.filter((item) => item.id !== widget.id));
                              setMenuId(null);
                            }}
                          >
                            {t("liRemoveWidget")}
                          </button>
                        </div>
                      ) : null}
                      <div className="mt-1 flex items-end justify-between gap-3">
                        <p className="text-[32px] font-semibold tabular-nums leading-none text-ink">
                          <span key={shown?.value ?? "empty"} className="vl-rise inline-block">
                            {shown?.unavailable ? "—" : shown?.value ?? "—"}
                          </span>
                        </p>
                        {shown?.trend ? <Spark points={shown.trend} /> : null}
                      </div>
                      <p className="mt-1.5 truncate text-[12px] text-ink-faint">
                        {def ? cameraName(def.camera_id) : ""}
                        {` · ${windowLabel}`}
                        {!historical && def?.metric_type === "occupancy_current" ? " · עכשיו" : ""}
                      </p>
                      {historical ? <p className="mt-0.5 truncate text-[11px] text-[#EAA044]">{t("x2HistoricalMetric")}</p> : null}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        )}
      </section>
    );
  }

  return (
    <section
      className={
        experience
          ? "x2-panel flex min-h-0 flex-col overflow-hidden"
          : "flex min-h-0 flex-col border-t border-border bg-canvas"
      }
      data-testid="live-analytics"
      dir="rtl"
    >
      <div className="flex items-center gap-2 px-2.5 py-1.5">
        <span className="text-[13px] font-medium text-ink">{experience ? t("x2Analytics") : t("liAnalytics")}</span>
        <button
          type="button"
          data-testid="analytics-add"
          onClick={() => setPicker((open) => !open)}
          className="ms-auto rounded-sm border border-border px-2 py-0.5 text-[12px] text-ink-muted hover:text-ink"
        >
          {t("liAddMetric")}
        </button>
      </div>
      {picker ? (
        <div className="border-b border-border bg-surface px-2 py-2" data-testid="analytics-picker">
          {available.length === 0 ? (
            <p className="text-[13px] text-ink-muted">
              {definitions.length === 0 ? t("liNoMetrics") : t("liAddMetric")}
              {" · "}
              <Link href={configureHref} className="text-accent hover:underline">
                {t("liConfigureMetric")}
              </Link>
            </p>
          ) : (
            <ul className="flex max-h-36 flex-col gap-1 overflow-y-auto">
              {available.map((def) => (
                <li key={def.id}>
                  <button
                    type="button"
                    className="flex w-full items-center justify-between gap-2 rounded-sm px-1.5 py-1 text-start text-[13px] text-ink hover:bg-toolbar"
                    onClick={() => {
                      persist([
                        ...widgets,
                        { id: def.id, cameraId: def.camera_id, size: "compact", windowId: "15m" },
                      ]);
                      setPicker(false);
                    }}
                  >
                    <span className="truncate">{def.name}</span>
                    <span className="shrink-0 text-[12px] text-ink-faint">{cameraName(def.camera_id)}</span>
                  </button>
                </li>
              ))}
              <li>
                <Link href={configureHref} className="block px-1.5 py-1 text-[12px] text-accent hover:underline">
                  {t("liConfigureMetric")}
                </Link>
              </li>
            </ul>
          )}
        </div>
      ) : null}
      <div className="min-h-0 flex-1 overflow-y-auto p-1.5">
        {!ready ? null : widgets.length === 0 ? (
          <p className="px-2 py-3 text-[13px] text-ink-muted" data-testid="analytics-empty">
            {definitions.length === 0 ? t("liNoMetrics") : t("liAddMetric")}
            {" · "}
            <Link href={configureHref} className="text-accent hover:underline">
              {t("liConfigureMetric")}
            </Link>
          </p>
        ) : (
          <ul className={experience ? "grid grid-cols-2 gap-2" : "grid grid-cols-1 gap-1.5 sm:grid-cols-2 xl:grid-cols-3"}>
            {widgets.map((widget, index) => {
              const def = definitions.find((item) => item.id === widget.id);
              const shown = values[widget.id];
              const windowLabel =
                widget.windowId === "1h" ? t("liWindow1h") : widget.windowId === "24h" ? t("liWindow24h") : t("liWindow15");
              return (
                <li
                  key={widget.id}
                  data-testid="analytics-widget"
                  className={experience ? "rounded-md bg-black/20 px-2.5 py-2" : "rounded-sm border border-border bg-surface px-2.5 py-2"}
                >
                  <div className="flex items-start justify-between gap-2">
                    <p className="truncate text-[13px] text-ink-muted">{def?.name ?? t("liMetricUnavailable")}</p>
                    <div className={`shrink-0 items-center gap-1 text-[11px] text-ink-faint ${experience ? "hidden" : "flex"}`}>
                      <button
                        type="button"
                        aria-label={t("liMoveUp")}
                        disabled={index === 0}
                        onClick={() => {
                          if (index === 0) return;
                          const next = widgets.slice();
                          const [item] = next.splice(index, 1);
                          next.splice(index - 1, 0, item!);
                          persist(next);
                        }}
                      >
                        ↑
                      </button>
                      <button
                        type="button"
                        aria-label={t("liMoveDown")}
                        disabled={index === widgets.length - 1}
                        onClick={() => {
                          if (index >= widgets.length - 1) return;
                          const next = widgets.slice();
                          const [item] = next.splice(index, 1);
                          next.splice(index + 1, 0, item!);
                          persist(next);
                        }}
                      >
                        ↓
                      </button>
                    </div>
                  </div>
                  <div className="mt-1 flex items-end justify-between gap-2">
                    <p className={`${experience ? "text-[28px]" : "text-[24px]"} font-semibold tabular-nums leading-none text-ink`}>
                      <span key={shown?.value ?? "empty"} className={experience ? "vl-rise inline-block" : undefined}>
                        {shown?.unavailable ? "—" : shown?.value ?? "—"}
                      </span>
                    </p>
                    {(experience || widget.size === "expanded") && shown?.trend ? <Spark points={shown.trend} /> : null}
                  </div>
                  <p className="mt-1 truncate text-[12px] text-ink-faint">
                    {shown?.unit ? `${shown.unit} · ` : ""}
                    {def ? cameraName(def.camera_id) : ""}
                    {` · ${windowLabel}`}
                    {def?.metric_type === "occupancy_current" ? " · עכשיו" : ""}
                  </p>
                  {widget.size === "expanded" && shown?.updatedAt ? (
                    <p className="mt-0.5 text-[11px] text-ink-faint">
                      {t("liUpdated")}{" "}
                      {new Date(shown.updatedAt).toLocaleTimeString("he-IL", { hour: "2-digit", minute: "2-digit" })}
                    </p>
                  ) : null}
                  <div className="mt-1.5 flex flex-wrap gap-1">
                    {(["15m", "1h", "24h"] as AlertWindowId[]).map((id) => (
                      <button
                        key={id}
                        type="button"
                        aria-pressed={widget.windowId === id}
                        onClick={() =>
                          persist(widgets.map((item) => (item.id === widget.id ? { ...item, windowId: id } : item)))
                        }
                        className={`rounded-sm border px-1.5 py-0.5 text-[11px] ${
                          widget.windowId === id ? "border-accent text-ink" : "border-border text-ink-faint"
                        }`}
                      >
                        {id === "15m" ? t("liWindow15") : id === "1h" ? t("liWindow1h") : t("liWindow24h")}
                      </button>
                    ))}
                    <button
                      type="button"
                      onClick={() =>
                        persist(
                          widgets.map((item) =>
                            item.id === widget.id
                              ? { ...item, size: item.size === "expanded" ? "compact" : "expanded" }
                              : item,
                          ),
                        )
                      }
                      className="rounded-sm border border-border px-1.5 py-0.5 text-[11px] text-ink-faint"
                    >
                      {widget.size === "expanded" ? t("liWidgetCompact") : t("liWidgetExpand")}
                    </button>
                    <button
                      type="button"
                      data-testid="analytics-remove"
                      onClick={() => persist(widgets.filter((item) => item.id !== widget.id))}
                      className="rounded-sm border border-border px-1.5 py-0.5 text-[11px] text-ink-faint"
                    >
                      {t("liRemoveWidget")}
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </section>
  );
}
