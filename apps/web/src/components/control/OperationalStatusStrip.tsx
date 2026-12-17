"use client";

import { AlertTriangle, Camera, Scale, Siren } from "lucide-react";
import { t } from "@/i18n/he";
import type { AlertWindowId } from "@/lib/live-intelligence";

type Props = {
  analyzed: number | null;
  enabled: number;
  disabled: number;
  connecting: number;
  unavailable: number;
  activeRules: number | null;
  criticalAlerts: number | null;
  recentAlerts: number | null;
  windowId: AlertWindowId;
  onWindow: (id: AlertWindowId) => void;
};

const WINDOWS: { id: AlertWindowId; label: string }[] = [
  { id: "15m", label: t("liWindow15") },
  { id: "1h", label: t("liWindow1h") },
  { id: "24h", label: t("liWindow24h") },
];

function valueText(value: number | null): string {
  return value == null ? "—" : String(value);
}

/**
 * Four operational metrics. Alert numbers are server counts for the selected window.
 * Camera and rule counts ignore that window.
 */
export function OperationalStatusStrip({
  analyzed,
  enabled,
  disabled,
  connecting,
  unavailable,
  activeRules,
  criticalAlerts,
  recentAlerts,
  windowId,
  onWindow,
}: Props) {
  const cameraHint = [
    `${t("liEnabledShort")} ${enabled}`,
    disabled > 0 ? `${t("liDisabledShort")} ${disabled}` : null,
    connecting > 0 ? `${t("liConnectingShort")} ${connecting}` : null,
    unavailable > 0 ? `${t("liUnavailableShort")} ${unavailable}` : null,
  ]
    .filter(Boolean)
    .join(" · ");

  const tiles = [
    {
      key: "cameras",
      label: t("liCamerasAnalyzed"),
      value: valueText(analyzed),
      hint: cameraHint,
      tone: unavailable > 0 ? "warning" : "success",
      Icon: Camera,
    },
    {
      key: "rules",
      label: t("liRulesActive"),
      value: valueText(activeRules),
      hint: activeRules == null ? t("liMetricUnavailable") : undefined,
      tone: "info" as const,
      Icon: Scale,
    },
    {
      key: "critical",
      label: t("liCriticalAlerts"),
      value: valueText(criticalAlerts),
      hint: criticalAlerts == null ? t("liMetricUnavailable") : undefined,
      tone: (criticalAlerts ?? 0) > 0 ? "danger" : "muted",
      Icon: Siren,
    },
    {
      key: "recent",
      label: t("liRecentAlerts"),
      value: valueText(recentAlerts),
      hint: recentAlerts == null ? t("liMetricUnavailable") : undefined,
      tone: "muted" as const,
      Icon: AlertTriangle,
    },
  ];

  return (
    <div className="flex flex-col gap-1.5" data-testid="ops-status-strip">
      <div className="flex items-center justify-end gap-1 text-[12px] text-ink-muted">
        <span>{t("liWindowLabel")}</span>
        {WINDOWS.map((option) => (
          <button
            key={option.id}
            type="button"
            data-testid={`alert-window-${option.id}`}
            aria-pressed={windowId === option.id}
            onClick={() => onWindow(option.id)}
            className={`rounded-sm border px-2 py-0.5 ${
              windowId === option.id
                ? "border-accent bg-accent-soft text-ink"
                : "border-border text-ink-muted hover:bg-white/5"
            }`}
          >
            {option.label}
          </button>
        ))}
      </div>
      <div className="grid grid-cols-2 gap-1.5 xl:grid-cols-4">
        {tiles.map((tile) => {
          const Icon = tile.Icon;
          const valueClass =
            tile.tone === "danger"
              ? "text-danger"
              : tile.tone === "warning"
                ? "text-warning"
                : tile.tone === "success"
                  ? "text-success"
                  : "text-ink";
          return (
            <div
              key={tile.key}
              className="flex h-[68px] items-center gap-3 rounded-sm border border-border bg-surface px-3"
              data-testid={`ops-status-${tile.key}`}
            >
              <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-sm bg-toolbar text-ink-muted">
                <Icon className="h-5 w-5" strokeWidth={1.75} aria-hidden />
              </span>
              <div className="min-w-0 leading-tight">
                <div className={`text-[26px] font-semibold tabular-nums leading-none ${valueClass}`}>
                  {tile.value}
                </div>
                <div className="mt-1 truncate text-[13px] font-medium text-ink-muted">{tile.label}</div>
                {tile.hint ? <div className="truncate text-[12px] text-ink-faint">{tile.hint}</div> : null}
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
