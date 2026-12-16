"use client";

import { activityActionHe, dispositionHe } from "@/lib/event-workspace";
import { formatDateTime } from "@/lib/format";
import type { EventActivityItem } from "@/lib/types";
import { t } from "@/i18n/he";

type Props = {
  items: EventActivityItem[];
  loading?: boolean;
};

export function EventActivityHistory({ items, loading = false }: Props) {
  return (
    <div className="glass space-y-3 rounded-lg p-4" data-testid="event-activity-history">
      <p className="text-xs font-medium text-ink-muted">{t("activityHistory")}</p>
      {loading ? (
        <p className="text-sm text-ink-muted">{t("loading")}</p>
      ) : items.length === 0 ? (
        <p className="text-sm text-ink-muted">{t("activityEmpty")}</p>
      ) : (
        <ol className="space-y-3 border-s border-white/10 ps-3">
          {items.map((row) => {
            const meta = row.metadata ?? {};
            const note =
              typeof meta.text === "string"
                ? meta.text
                : typeof meta.reason === "string"
                  ? meta.reason
                  : typeof meta.note === "string"
                    ? meta.note
                    : null;
            const disp =
              typeof meta.disposition === "string"
                ? dispositionHe(meta.disposition)
                : typeof row.new?.resolution_disposition === "string"
                  ? dispositionHe(String(row.new.resolution_disposition))
                  : null;
            return (
              <li key={row.id} className="relative text-sm" data-testid="event-activity-row">
                <span className="absolute -start-[0.91rem] top-1.5 h-2 w-2 rounded-full bg-accent/70" />
                <div className="font-medium text-ink">{activityActionHe(row.action)}</div>
                <div className="text-xs text-ink-muted">
                  {formatDateTime(row.created_at)}
                  {row.actor_username ? ` · ${row.actor_username}` : null}
                </div>
                {disp ? <div className="mt-0.5 text-xs text-ink-faint">{disp}</div> : null}
                {note ? <div className="mt-1 text-xs text-ink-muted">{note}</div> : null}
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}
