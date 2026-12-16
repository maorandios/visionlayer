"use client";

import { AlertTriangle, Camera, CameraOff, Loader } from "lucide-react";
import type { EventCounts } from "@/lib/types";
import { t } from "@/i18n/he";

type Props = {
  camerasOnline: number;
  /** Offline / source error / connecting — excludes intentionally disabled. */
  camerasUnavailable: number;
  /** Intentionally disabled cameras (not treated as connection failure). */
  camerasDisabled?: number;
  counts: EventCounts | null;
  newCritical: number;
};

type Tone = "success" | "danger" | "warning" | "muted" | "info";

/**
 * Four compact operational status tiles — value kept close to label.
 * Server-derived metrics only; not oversized SaaS KPI cards.
 */
export function OperationalStatusStrip({
  camerasOnline,
  camerasUnavailable,
  camerasDisabled = 0,
  counts,
  newCritical,
}: Props) {
  const inProgress = counts?.by_state?.in_progress ?? 0;

  const tiles: Array<{
    key: string;
    label: string;
    hint?: string;
    value: number;
    tone: Tone;
    Icon: typeof Camera;
  }> = [
    {
      key: "cam-ok",
      label: t("statusStripCamOnline"),
      value: camerasOnline,
      tone: "success",
      Icon: Camera,
    },
    {
      key: "cam-down",
      label: t("statusStripCamDown"),
      hint:
        camerasDisabled > 0
          ? `${t("statusStripCamDisabled")}: ${camerasDisabled}`
          : undefined,
      value: camerasUnavailable,
      tone: camerasUnavailable > 0 ? "danger" : "muted",
      Icon: CameraOff,
    },
    {
      key: "ev-new-crit",
      label: t("statusStripNewCritical"),
      value: newCritical,
      tone: newCritical > 0 ? "danger" : "muted",
      Icon: AlertTriangle,
    },
    {
      key: "ev-progress",
      label: t("statusStripInProgress"),
      value: inProgress,
      tone: inProgress > 0 ? "warning" : "muted",
      Icon: Loader,
    },
  ];

  return (
    <div
      className="grid grid-cols-2 gap-1.5 sm:grid-cols-4"
      data-testid="ops-status-strip"
    >
      {tiles.map((tile) => {
        const Icon = tile.Icon;
        const valueClass =
          tile.tone === "danger"
            ? "text-danger"
            : tile.tone === "warning"
              ? "text-warning"
              : tile.tone === "success"
                ? "text-success"
                : tile.tone === "info"
                  ? "text-[color:var(--color-info)]"
                  : "text-ink";
        const iconClass =
          tile.tone === "danger"
            ? "text-danger"
            : tile.tone === "warning"
              ? "text-warning"
              : tile.tone === "success"
                ? "text-success"
                : "text-ink-muted";

        return (
          <div
            key={tile.key}
            className="flex h-[64px] items-center gap-3 rounded-sm border border-border bg-surface px-3 py-2"
            data-testid={`ops-status-${tile.key}`}
          >
            <span
              className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-sm bg-toolbar ${iconClass}`}
              aria-hidden
            >
              <Icon className="h-5 w-5" strokeWidth={1.75} />
            </span>
            <div className="min-w-0 flex-1 leading-tight">
              <div className={`text-[26px] font-semibold tabular-nums leading-none ${valueClass}`}>
                {tile.value}
              </div>
              <div className="mt-1 truncate text-[13px] font-medium text-ink-muted">{tile.label}</div>
              {tile.hint ? (
                <div className="truncate text-[12px] text-ink-faint">{tile.hint}</div>
              ) : null}
            </div>
          </div>
        );
      })}
    </div>
  );
}
