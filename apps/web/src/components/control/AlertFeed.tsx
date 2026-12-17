"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { EventThumbnail } from "@/components/events/EventThumbnail";
import { t } from "@/i18n/he";
import { feedSeverityLabel, type FeedSeverity } from "@/lib/live-intelligence";
import { objectClassHe } from "@/lib/format";
import type { EventItem } from "@/lib/types";

const FILTERS: { id: FeedSeverity; label: string }[] = [
  { id: "all", label: t("liSeverityAll") },
  { id: "critical", label: "קריטי" },
  { id: "warning", label: "אזהרה" },
  { id: "info", label: "מידע" },
];

function clock(iso: string): string {
  try {
    const date = new Date(iso);
    const time = new Intl.DateTimeFormat("he-IL", {
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    }).format(date);
    if (date.toDateString() === new Date().toDateString()) return time;
    const day = new Intl.DateTimeFormat("he-IL", { day: "2-digit", month: "2-digit" }).format(date);
    return `${day} ${time}`;
  } catch {
    return iso;
  }
}

type Props = {
  events: EventItem[];
  token: string | null;
  cameraName: (id: string) => string;
  severity: FeedSeverity;
  onSeverity: (id: FeedSeverity) => void;
  onSelect: (id: string) => void;
  selectedId: string | null;
  onLoadMore: () => void;
  hasMore: boolean;
  loadingMore: boolean;
};

export function AlertFeed({
  events,
  token,
  cameraName,
  severity,
  onSeverity,
  onSelect,
  selectedId,
  onLoadMore,
  hasMore,
  loadingMore,
}: Props) {
  const scroller = useRef<HTMLDivElement>(null);
  const atTop = useRef(true);
  const headRef = useRef<string | null>(null);
  const [unseen, setUnseen] = useState(0);

  useEffect(() => {
    const head = events[0]?.id ?? null;
    if (headRef.current && head && head !== headRef.current && !atTop.current) {
      setUnseen((count) => count + 1);
    }
    if (atTop.current) setUnseen(0);
    headRef.current = head;
  }, [events]);

  return (
    <div className="flex h-full min-h-0 flex-col" data-testid="live-alert-feed" dir="rtl">
      <div className="cc-toolbar flex flex-wrap items-center gap-1.5 px-2.5 py-2">
        <span className="text-[13px] font-medium text-ink">{t("liAlertFeed")}</span>
        <div className="ms-auto flex items-center gap-1">
          {FILTERS.map((filter) => (
            <button
              key={filter.id}
              type="button"
              data-testid={`alert-severity-${filter.id}`}
              aria-pressed={severity === filter.id}
              onClick={() => onSeverity(filter.id)}
              className={`rounded-sm border px-1.5 py-0.5 text-[12px] ${
                severity === filter.id
                  ? "border-accent bg-accent-soft text-ink"
                  : "border-border text-ink-muted"
              }`}
            >
              {filter.label}
            </button>
          ))}
        </div>
      </div>
      <div className="relative min-h-0 flex-1">
        {unseen > 0 ? (
          <button
            type="button"
            data-testid="alert-jump-new"
            onClick={() => {
              if (scroller.current) scroller.current.scrollTop = 0;
              atTop.current = true;
              setUnseen(0);
            }}
            className="absolute inset-x-3 top-2 z-10 rounded-sm border border-accent bg-header px-2 py-1 text-[12px] text-ink"
          >
            {unseen} {t("liNewAlerts")}
          </button>
        ) : null}
        <div
          ref={scroller}
          className="h-full overflow-y-auto"
          onScroll={(event) => {
            atTop.current = event.currentTarget.scrollTop < 48;
          }}
        >
          {events.length === 0 ? (
            <p className="px-3 py-8 text-center text-[13px] text-ink-muted">{t("liAlertEmpty")}</p>
          ) : (
            <ul className="flex flex-col gap-1.5 p-1.5">
              {events.map((item) => {
                const strip =
                  item.severity === "critical"
                    ? "border-s-danger"
                    : item.severity === "warning"
                      ? "border-s-warning"
                      : "border-s-[color:var(--color-info)]";
                const title = item.message_he?.trim() || objectClassHe(item.object_class);
                return (
                  <li key={item.id}>
                    <button
                      type="button"
                      data-testid="alert-card"
                      data-event-id={item.id}
                      aria-pressed={selectedId === item.id}
                      onClick={() => onSelect(item.id)}
                      className={`flex w-full gap-2 rounded-sm border border-border border-s-2 bg-surface p-1.5 text-start ${strip} ${
                        selectedId === item.id ? "bg-selected" : ""
                      }`}
                    >
                      <EventThumbnail
                        token={token}
                        eventId={item.id}
                        hasSnapshot={Boolean(item.has_snapshot)}
                        className="flex h-20 w-28 shrink-0 items-center justify-center overflow-hidden rounded-sm border border-border bg-black"
                      />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-[14px] font-medium text-ink">{title}</span>
                        <span className="mt-0.5 block truncate text-[13px] text-ink-muted">
                          {cameraName(item.camera_id)}
                          {item.object_class ? ` · ${objectClassHe(item.object_class)}` : ""}
                        </span>
                        <span className="mt-1 flex items-center justify-between gap-2 text-[12px] text-ink-faint">
                          <span className="tabular-nums" dir="ltr">
                            {clock(item.started_at || item.created_at)}
                          </span>
                          <span>{feedSeverityLabel(item.severity)}</span>
                        </span>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
          <div className="flex items-center justify-between px-2 py-2 text-[12px]">
            {hasMore ? (
              <button
                type="button"
                data-testid="alert-load-more"
                disabled={loadingMore}
                onClick={onLoadMore}
                className="text-ink-muted hover:text-ink"
              >
                {loadingMore ? t("loading") : t("liOlderAlerts")}
              </button>
            ) : (
              <span />
            )}
            <Link href="/events" className="text-accent hover:underline">
              {t("liAllHistory")}
            </Link>
          </div>
        </div>
      </div>
    </div>
  );
}
