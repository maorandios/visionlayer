"use client";

import { Chip } from "@/components/ui/Chip";
import { EventThumbnail } from "@/components/events/EventThumbnail";
import { EmptyBlock, LoadingBlock } from "@/components/ui/StateBlock";
import { eventTitle } from "@/lib/event-timeline";
import { severityTone, stateTone } from "@/lib/event-workspace";
import { formatDateTime, objectClassHe, severityHe, stateHe } from "@/lib/format";
import type { EventItem } from "@/lib/types";
import { t } from "@/i18n/he";

type Props = {
  events: EventItem[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  loading?: boolean;
  cameraName: (id: string) => string;
  operatorName?: (id: string | null | undefined) => string;
  token: string | null;
  hasMore?: boolean;
  loadingMore?: boolean;
  onLoadMore?: () => void;
  emptyMessage?: string;
};

export function EventQueue({
  events,
  selectedId,
  onSelect,
  loading = false,
  cameraName,
  operatorName,
  token,
  hasMore = false,
  loadingMore = false,
  onLoadMore,
  emptyMessage,
}: Props) {
  if (loading && events.length === 0) return <LoadingBlock />;
  if (events.length === 0) {
    return <EmptyBlock message={emptyMessage ?? t("emptyEvents")} hint={t("eventsEmptyHint")} />;
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col" data-testid="event-queue">
      <ul className="min-h-0 flex-1 space-y-1 overflow-y-auto overscroll-contain pe-1">
        {events.map((ev) => {
          const selected = ev.id === selectedId;
          const title = eventTitle(ev, objectClassHe(ev.object_class));
          const assignee =
            ev.assigned_user_id && operatorName
              ? operatorName(ev.assigned_user_id)
              : ev.assigned_user_id
                ? ev.assigned_user_id
                : null;
          return (
            <li key={ev.id}>
              <button
                type="button"
                data-testid="event-queue-row"
                data-event-id={ev.id}
                data-selected={selected ? "true" : "false"}
                onClick={() => onSelect(ev.id)}
                className={`flex w-full gap-2.5 rounded-sm border px-2.5 py-2 text-start transition ${
                  selected
                    ? "border-accent/50 bg-selected"
                    : "border-transparent hover:border-border hover:bg-toolbar/60"
                }`}
              >
                <EventThumbnail
                  token={token}
                  eventId={ev.id}
                  hasSnapshot={Boolean(ev.has_snapshot)}
                  className="flex h-12 w-12 shrink-0 items-center justify-center overflow-hidden rounded-sm border border-border bg-toolbar"
                />
                <span className="min-w-0 flex-1">
                  <span className="mb-1 flex flex-wrap items-center gap-1.5">
                    <Chip tone={severityTone(ev.severity)}>{severityHe(ev.severity)}</Chip>
                    <Chip tone={stateTone(ev.state)}>{stateHe(ev.state)}</Chip>
                  </span>
                  <span className="block truncate text-[14px] font-semibold text-ink">{title}</span>
                  <span className="mt-0.5 block truncate text-[12px] text-ink-muted">
                    {cameraName(ev.camera_id)} · {formatDateTime(ev.started_at)}
                  </span>
                  {assignee ? (
                    <span className="mt-0.5 block truncate text-[12px] text-ink-faint">
                      {t("assignedOperator")}: {assignee}
                    </span>
                  ) : null}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
      {hasMore && onLoadMore ? (
        <button
          type="button"
          className="mt-2 w-full rounded-md border border-border px-3 py-2 text-sm text-ink-muted hover:bg-white/5"
          onClick={onLoadMore}
          disabled={loadingMore}
          data-testid="event-queue-load-more"
        >
          {loadingMore ? t("loading") : t("loadMoreEvents")}
        </button>
      ) : null}
    </div>
  );
}
