"use client";

import { useState } from "react";
import type { EventListParams, EventResolutionDisposition } from "@/lib/types";
import { DISPOSITIONS } from "@/lib/event-workspace";
import { t } from "@/i18n/he";

export type EventFilterModel = EventListParams & {
  sort?: "created_at" | "severity";
};

type CameraOpt = { id: string; name: string };
type UserOpt = { id: string; username: string };

type Props = {
  value: EventFilterModel;
  onChange: (next: EventFilterModel) => void;
  cameras: CameraOpt[];
  operators?: UserOpt[];
  hideCamera?: boolean;
  scenarios?: Array<{ id: string; label: string }>;
  objectClasses?: string[];
  /** When set, enables "assigned to me" filter using the real user id. */
  currentUserId?: string | null;
};

const selectCls =
  "h-8 max-w-full rounded-sm border border-border bg-surface px-2 text-[13px] text-ink";

export function EventFilters({
  value,
  onChange,
  cameras,
  operators = [],
  hideCamera = false,
  scenarios = [],
  objectClasses = [],
  currentUserId = null,
}: Props) {
  const [advanced, setAdvanced] = useState(false);

  function patch(partial: Partial<EventFilterModel>) {
    onChange({ ...value, ...partial });
  }

  return (
    <div className="space-y-2" data-testid="event-filters" aria-label={t("filterToolbar")}>
      <div className="flex flex-wrap items-end gap-2">
        {!hideCamera ? (
          <label className="space-y-0.5 text-[12px] text-ink-muted">
            <span>{t("camera")}</span>
            <select
              className={selectCls}
              value={value.camera_id ?? ""}
              onChange={(e) => patch({ camera_id: e.target.value || undefined })}
              data-testid="filter-camera"
            >
              <option value="">{t("filterAllCameras")}</option>
              {cameras.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
          </label>
        ) : null}

        <label className="space-y-0.5 text-[12px] text-ink-muted">
          <span>{t("state")}</span>
          <select
            className={selectCls}
            value={value.state ?? ""}
            onChange={(e) => patch({ state: e.target.value || undefined })}
            data-testid="filter-state"
          >
            <option value="">{t("filterAllStates")}</option>
            <option value="new">{t("stateNew")}</option>
            <option value="in_progress">{t("stateInProgress")}</option>
            <option value="resolved">{t("stateResolved")}</option>
            <option value="acknowledged">{t("stateAcknowledged")}</option>
          </select>
        </label>

        <label className="space-y-0.5 text-[12px] text-ink-muted">
          <span>{t("severity")}</span>
          <select
            className={selectCls}
            value={value.severity ?? ""}
            onChange={(e) => patch({ severity: e.target.value || undefined })}
            data-testid="filter-severity"
          >
            <option value="">{t("filterAllSeverities")}</option>
            <option value="info">{t("severityInfo")}</option>
            <option value="warning">{t("severityWarning")}</option>
            <option value="critical">{t("severityCritical")}</option>
          </select>
        </label>

        <label className="space-y-0.5 text-[12px] text-ink-muted">
          <span>{t("filterDateFrom")}</span>
          <input
            type="datetime-local"
            className={selectCls}
            value={toLocalInput(value.created_from)}
            onChange={(e) => patch({ created_from: fromLocalInput(e.target.value) })}
            data-testid="filter-from"
          />
        </label>

        <button
          type="button"
          className="rounded-sm border border-border px-2 py-1.5 text-[12px] text-ink-muted hover:bg-toolbar"
          data-testid="filter-advanced-toggle"
          aria-expanded={advanced}
          onClick={() => setAdvanced((v) => !v)}
        >
          {advanced ? t("filtersHideAdvanced") : t("filtersShowAdvanced")}
        </button>
      </div>

      {advanced ? (
        <div
          className="flex flex-wrap items-end gap-2 border border-border bg-muted/40 p-2"
          data-testid="filter-advanced"
        >
          <label className="space-y-0.5 text-[11px] text-ink-muted">
            <span>{t("filterDateTo")}</span>
            <input
              type="datetime-local"
              className={selectCls}
              value={toLocalInput(value.created_to)}
              onChange={(e) => patch({ created_to: fromLocalInput(e.target.value) })}
              data-testid="filter-to"
            />
          </label>

          {scenarios.length > 0 ? (
            <label className="space-y-0.5 text-[11px] text-ink-muted">
              <span>{t("eventScenario")}</span>
              <select
                className={selectCls}
                value={value.scenario_id ?? ""}
                onChange={(e) => patch({ scenario_id: e.target.value || undefined })}
                data-testid="filter-scenario"
              >
                <option value="">{t("filterAllScenarios")}</option>
                {scenarios.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.label}
                  </option>
                ))}
              </select>
            </label>
          ) : null}

          {objectClasses.length > 0 ? (
            <label className="space-y-0.5 text-[11px] text-ink-muted">
              <span>{t("eventObject")}</span>
              <select
                className={selectCls}
                value={value.object_class ?? ""}
                onChange={(e) => patch({ object_class: e.target.value || undefined })}
                data-testid="filter-object-class"
              >
                <option value="">{t("filterAllClasses")}</option>
                {objectClasses.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </label>
          ) : null}

          {operators.length > 0 ? (
            <label className="space-y-0.5 text-[11px] text-ink-muted">
              <span>{t("assignedOperator")}</span>
              <select
                className={selectCls}
                value={value.assigned_user_id ?? ""}
                onChange={(e) => patch({ assigned_user_id: e.target.value || undefined })}
                data-testid="filter-operator"
              >
                <option value="">{t("filterAllOperators")}</option>
                {currentUserId ? (
                  <option value={currentUserId}>{t("filterAssignedToMe")}</option>
                ) : null}
                {operators
                  .filter((u) => u.id !== currentUserId)
                  .map((u) => (
                    <option key={u.id} value={u.id}>
                      {u.username}
                    </option>
                  ))}
              </select>
            </label>
          ) : null}

          <label className="space-y-0.5 text-[11px] text-ink-muted">
            <span>{t("dispositionLabel")}</span>
            <select
              className={selectCls}
              value={value.disposition ?? ""}
              onChange={(e) =>
                patch({
                  disposition: (e.target.value || undefined) as EventResolutionDisposition | undefined,
                })
              }
              data-testid="filter-disposition"
            >
              <option value="">{t("filterAllDispositions")}</option>
              {DISPOSITIONS.map((d) => (
                <option key={d.value} value={d.value}>
                  {d.labelHe}
                </option>
              ))}
            </select>
          </label>

          <label className="space-y-0.5 text-[11px] text-ink-muted">
            <span>מיון</span>
            <select
              className={selectCls}
              value={value.sort ?? "created_at"}
              onChange={(e) =>
                patch({ sort: e.target.value === "severity" ? "severity" : "created_at" })
              }
              data-testid="filter-sort"
            >
              <option value="created_at">{t("sortChronological")}</option>
              <option value="severity">{t("sortSeverity")}</option>
            </select>
          </label>
        </div>
      ) : null}
    </div>
  );
}

function toLocalInput(iso?: string): string {
  if (!iso) return "";
  try {
    const d = new Date(iso);
    const pad = (n: number) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
  } catch {
    return "";
  }
}

function fromLocalInput(local: string): string | undefined {
  if (!local) return undefined;
  const d = new Date(local);
  if (Number.isNaN(d.getTime())) return undefined;
  return d.toISOString();
}
