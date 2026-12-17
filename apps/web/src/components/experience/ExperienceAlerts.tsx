"use client";

import { Asterisk, Cctv, Flag, ScanEye, Siren } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { EventThumbnail } from "@/components/events/EventThumbnail";
import { t } from "@/i18n/he";
import { objectClassHe, severityHe } from "@/lib/format";
import { feedSeverityLabel, type FeedSeverity } from "@/lib/live-intelligence";
import type { EventItem, Rule } from "@/lib/types";
import { useAuth } from "@/providers/AuthProvider";
import { useCatalog } from "@/providers/CatalogProvider";

type Props = {
  events: EventItem[];
  cameraName: (id: string) => string;
  severity: FeedSeverity;
  onSeverity: (severity: FeedSeverity) => void;
  onOpen: (eventId: string) => void;
  hasMore: boolean;
  loadingMore: boolean;
  onLoadMore: () => void;
  /** Explicit filter. Absent in overview; off by default in focus. */
  focusCamera?: { id: string; name: string } | null;
  onlyCamera?: boolean;
  onOnlyCamera?: (value: boolean) => void;
};

const FILTERS: { id: FeedSeverity; label: string; severity?: string }[] = [
  { id: "all", label: t("liSeverityAll") },
  { id: "critical", label: t("severityCritical"), severity: "critical" },
  { id: "warning", label: t("severityWarning"), severity: "warning" },
  { id: "info", label: t("severityInfo"), severity: "info" },
];

const NOW_MS = 2 * 60 * 1000;
const RECENT_MS = 60 * 60 * 1000;
const VEHICLES = new Set(["car", "truck", "bus", "motorcycle", "bicycle"]);

function ageKind(iso: string): "now" | "recent" | "historical" {
  const delta = Date.now() - Date.parse(iso);
  if (!Number.isFinite(delta) || delta < NOW_MS) return "now";
  if (delta < RECENT_MS) return "recent";
  return "historical";
}

function accent(severity: string): string {
  if (severity === "critical") return "#E5484D";
  if (severity === "warning") return "#EAA044";
  return "#A0A5AA";
}

function SeverityIcon({ severity, className }: { severity: string; className?: string }) {
  const Icon = severity === "critical" ? Siren : severity === "warning" ? Flag : Asterisk;
  return <Icon className={className ?? "h-3.5 w-3.5"} aria-hidden />;
}

function postClock(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const day = new Intl.DateTimeFormat("he-IL", { day: "2-digit", month: "2-digit", year: "numeric" }).format(date);
  const time = new Intl.DateTimeFormat("he-IL", { hour: "2-digit", minute: "2-digit", hour12: false }).format(date);
  return `${day} ${time}`;
}

function storedRuleName(event: EventItem): string {
  const context = event.context?.rule_name;
  const payload = event.payload?.rule_name;
  const value = (typeof context === "string" ? context : typeof payload === "string" ? payload : "").trim();
  return value;
}

function definedObject(rule: Rule | undefined, eventClass: string | null): string {
  const classes = (rule?.conditions.object_classes ?? []).filter(Boolean);
  const families = rule?.conditions.object_families ?? [];
  const person = families.includes("PERSON") || classes.includes("person");
  const vehicle = families.includes("VEHICLE") || classes.some((item) => VEHICLES.has(item));
  if (person && vehicle) return "אדם / כלי רכב";
  if (person) return "אדם";
  if (vehicle) return "כלי רכב";
  if (classes.length > 0) return classes.map((item) => objectClassHe(item)).join(" / ");
  if (eventClass === "person") return "אדם";
  if (eventClass && VEHICLES.has(eventClass)) return "כלי רכב";
  return eventClass ? objectClassHe(eventClass) : "—";
}

/** Realtime alert column as a timeline. Opening a post inspects evidence and does not change the camera. */
export function ExperienceAlerts({
  events,
  cameraName,
  severity,
  onSeverity,
  onOpen,
  hasMore,
  loadingMore,
  onLoadMore,
  focusCamera = null,
  onlyCamera = false,
  onOnlyCamera,
}: Props) {
  const { token } = useAuth();
  const { ruleName, rules } = useCatalog();
  const ruleById = useMemo(() => new Map(rules.map((rule) => [rule.id, rule])), [rules]);
  const [, setTick] = useState(0);
  const seen = useRef<Set<string>>(new Set());
  const [freshId, setFreshId] = useState<string | null>(null);
  const visible = onlyCamera && focusCamera ? events.filter((event) => event.camera_id === focusCamera.id) : events;

  useEffect(() => {
    const id = window.setInterval(() => setTick((value) => value + 1), 30_000);
    return () => window.clearInterval(id);
  }, []);

  useEffect(() => {
    const newest = events[0];
    if (newest && seen.current.size > 0 && !seen.current.has(newest.id)) {
      setFreshId(newest.id);
      const timer = window.setTimeout(() => setFreshId((current) => (current === newest.id ? null : current)), 900);
      for (const event of events) seen.current.add(event.id);
      return () => window.clearTimeout(timer);
    }
    for (const event of events) seen.current.add(event.id);
    return undefined;
  }, [events]);

  return (
    <section className="flex h-full min-h-0 flex-col" data-testid="live-alert-feed" dir="rtl">
      <div className="flex flex-wrap items-center gap-2 px-3 py-2">
        <h2 className="inline-flex items-center gap-1.5 text-[14px] font-semibold text-ink">
          <span className="x2-live-dot shrink-0" aria-hidden />
          {t("liAlertFeed")}
        </h2>
        {focusCamera && onOnlyCamera ? (
          <button
            type="button"
            data-testid="alert-camera-filter"
            aria-pressed={onlyCamera}
            onClick={() => onOnlyCamera(!onlyCamera)}
            className={`rounded-md px-1.5 py-0.5 text-[11px] ${onlyCamera ? "bg-accent/15 text-accent" : "text-ink-faint hover:text-ink"}`}
          >
            {onlyCamera ? focusCamera.name : t("x2OnlyCamera")}
          </button>
        ) : null}
        <div className="ms-auto flex items-center rounded-[8px] border border-[#303637] bg-[#101213] p-1" role="group" aria-label={t("liAlertFeed")}>
          {FILTERS.map((filter) => {
            const active = severity === filter.id;
            return (
              <button
                key={filter.id}
                type="button"
                aria-pressed={active}
                onClick={() => onSeverity(filter.id)}
                className={`inline-flex items-center gap-1.5 rounded-[6px] px-2.5 py-1.5 text-[12px] text-ink-faint ${
                  active ? "bg-[#1C2021]" : "hover:bg-[#1C2021]/60"
                }`}
              >
                {filter.severity ? <SeverityIcon severity={filter.severity} className="h-3.5 w-3.5" /> : null}
                {filter.label}
              </button>
            );
          })}
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-2 pb-3">
        {visible.length === 0 ? <p className="px-1 py-6 text-center text-[13px] text-ink-muted">{t("liAlertEmpty")}</p> : null}
        {visible.length > 0 ? (
          <ul className="flex flex-col">
            {visible.map((event, index) => {
              const color = accent(event.severity);
              const kind = ageKind(event.created_at);
              const catalogName = event.rule_id ? ruleName(event.rule_id) : "";
              const title = storedRuleName(event) || (catalogName && catalogName !== "—" ? catalogName : "") || event.message_he?.trim() || t("liAlertFeed");
              const objectLine = definedObject(event.rule_id ? ruleById.get(event.rule_id) : undefined, event.object_class);
              return (
                <li key={event.id} className="relative">
                  {index < visible.length - 1 ? (
                    <span className="pointer-events-none absolute bottom-0 z-0 w-px bg-[#3C4346]" style={{ right: 7.5, top: 36 }} aria-hidden />
                  ) : null}
                  <button
                    type="button"
                    data-testid={index === 0 ? "alert-featured" : "alert-card"}
                    onClick={() => onOpen(event.id)}
                    title={postClock(event.created_at)}
                    className={`relative z-[1] flex w-full items-start gap-2.5 py-2.5 text-start ${freshId === event.id ? "vl-rise" : ""}`}
                  >
                    <span className="flex h-4 w-4 shrink-0 items-center justify-center" style={{ color }}>
                      <SeverityIcon severity={event.severity} className="h-3.5 w-3.5" />
                    </span>
                    <span className="flex min-w-0 flex-1 items-stretch gap-2.5">
                      <span className="flex min-w-0 flex-1 flex-col">
                        <span className="flex items-center justify-between gap-2">
                          <span className="text-[12px] font-medium leading-4" style={{ color }}>
                            {severityHe(event.severity) || feedSeverityLabel(event.severity)}
                          </span>
                          <time className={`shrink-0 text-[11px] tabular-nums ${kind === "now" ? "text-accent" : "text-ink-faint"}`} dateTime={event.created_at}>
                            {postClock(event.created_at)}
                          </time>
                        </span>
                        <span className="mt-1 truncate text-[14px] font-medium leading-snug text-ink">{title}</span>
                        <span className="mt-0.5 flex min-w-0 items-center gap-1 text-[12px] text-ink-muted">
                          <Cctv className="h-3 w-3 shrink-0 text-ink-faint" aria-hidden />
                          <span className="truncate">{cameraName(event.camera_id)}</span>
                        </span>
                        <span className="mt-0.5 flex min-w-0 items-center gap-1 text-[12px] text-[#E6E8EA]/80">
                          <ScanEye className="h-3 w-3 shrink-0 text-ink-faint" aria-hidden />
                          <span className="truncate">{objectLine}</span>
                        </span>
                      </span>
                      <EventThumbnail
                        token={token}
                        eventId={event.id}
                        hasSnapshot={Boolean(event.has_snapshot)}
                        className="h-[92px] w-[92px] shrink-0 self-center overflow-hidden rounded-[8px] bg-[#101213] object-cover"
                      />
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        ) : null}
        {hasMore ? (
          <button type="button" className="w-full py-2 text-[12px] text-ink-muted hover:text-ink" disabled={loadingMore} onClick={onLoadMore}>
            {loadingMore ? t("loading") : t("liOlderAlerts")}
          </button>
        ) : null}
      </div>
    </section>
  );
}
