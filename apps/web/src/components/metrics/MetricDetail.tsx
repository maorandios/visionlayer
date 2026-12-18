"use client";

import { useEffect, useState } from "react";
import { MetricChart } from "@/components/metrics/MetricChart";
import { api } from "@/lib/api";
import { availabilityLabel, chartKind, formatMetricValue, unitLabel, WINDOW_LABELS } from "@/lib/metric-display";
import type { MetricDefinition, MetricReading } from "@/lib/metric-wizard/types";
import { METRIC_OBJECT_LABELS, metricTypeConfig } from "@/lib/vision-capabilities";
import { useAuth } from "@/providers/AuthProvider";

const WINDOWS = ["last_15m", "last_1h", "today", "last_24h", "last_7d"];

export function MetricDetail({
  metric,
  place,
  onClose,
  onEdit,
}: {
  metric: MetricDefinition;
  place: string;
  onClose: () => void;
  onEdit: () => void;
}) {
  const { token } = useAuth();
  const [windowId, setWindowId] = useState(String(metric.params?.window ?? "last_15m"));
  const [reading, setReading] = useState<MetricReading | null>(null);

  useEffect(() => {
    if (!token) return;
    let active = true;
    const load = () => {
      api.metrics.reading(token, metric.id, windowId).then((row) => {
        if (active) setReading(row);
      }).catch(() => {
        if (active) setReading(null);
      });
    };
    load();
    const timer = window.setInterval(load, 5_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [token, metric.id, windowId]);

  const comparison = reading?.comparison;
  const ratio = comparison?.change_ratio;
  const missing = !reading || reading.value == null;

  return (
    <div className="space-y-3 p-3" data-testid="metric-detail" dir="rtl">
      <div className="flex items-center justify-between">
        <button type="button" className="text-[12px] text-ink-faint" onClick={onClose}>
          חזרה למדדים
        </button>
        <button type="button" className="text-[12px] text-ink-muted" onClick={onEdit}>
          עריכה
        </button>
      </div>
      <p className="text-[13px] text-ink-muted">{metric.name}</p>
      <p className={`text-[36px] font-semibold tabular-nums leading-none ${missing ? "text-ink-faint" : "text-ink"}`} data-testid="metric-detail-value">
        {formatMetricValue(reading)}
      </p>
      <p className="text-[12px] text-ink-faint">
        {unitLabel(reading?.unit ?? "")} · {WINDOW_LABELS[windowId] ?? windowId} · {availabilityLabel(reading)}
      </p>
      <label className="block text-[12px] text-ink-faint">
        טווח
        <select className="mt-1 w-full rounded-[8px] bg-[#1C2021] px-2 py-2 text-ink" value={windowId} onChange={(event) => setWindowId(event.target.value)}>
          {WINDOWS.map((item) => (
            <option key={item} value={item}>
              {WINDOW_LABELS[item]}
            </option>
          ))}
        </select>
      </label>
      <MetricChart points={reading?.series ?? []} kind={chartKind(metric.metric_type)} breakdown={reading?.breakdown} />
      {reading?.partial ? <p className="text-[12px] text-[#EAA044]">הכיסוי חלקי. הערך אינו סכום של כל התקופה.</p> : null}
      {missing ? <p className="text-[12px] text-ink-faint" data-testid="metric-missing">אין נתון זמין. ערך חסר אינו מוצג כאפס.</p> : null}
      <dl className="grid grid-cols-3 gap-2 text-[12px] text-ink-muted">
        <div>
          <dt>מינימום</dt>
          <dd className="text-ink">{reading?.stats?.min ?? "—"}</dd>
        </div>
        <div>
          <dt>מקסימום</dt>
          <dd className="text-ink">{reading?.stats?.max ?? "—"}</dd>
        </div>
        <div>
          <dt>ממוצע</dt>
          <dd className="text-ink">{reading?.stats?.avg ?? "—"}</dd>
        </div>
      </dl>
      <div data-testid="metric-comparison">
        <p className="text-[12px] text-ink-faint">תקופה קודמת</p>
        <p className="text-[13px] text-ink">
          {comparison?.previous == null ? "—" : comparison.previous}
          {ratio == null ? ` · ${comparison?.reason ?? "אין אחוז שינוי"}` : ` · ${Math.round(ratio * 1000) / 10}%`}
        </p>
      </div>
      <div className="text-[12px] text-ink-faint">
        <p>כיסוי: {reading?.coverage_seconds == null ? "—" : `${Math.round(reading.coverage_seconds)} שנ׳`}</p>
        <p>
          {metricTypeConfig(metric.metric_type).label} · {METRIC_OBJECT_LABELS[metric.object_type] ?? metric.object_type} · {place}
        </p>
        {metric.params?.threshold_seconds ? <p>סף: {String(metric.params.threshold_seconds)}</p> : null}
        {(reading?.limitations ?? []).map((item) => (
          <p key={item}>{item}</p>
        ))}
      </div>
    </div>
  );
}
