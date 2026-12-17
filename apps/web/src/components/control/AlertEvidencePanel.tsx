"use client";

import { Play } from "lucide-react";
import { useEffect, useState } from "react";
import { EventThumbnail } from "@/components/events/EventThumbnail";
import { LoadingBlock } from "@/components/ui/StateBlock";
import { t } from "@/i18n/he";
import { api } from "@/lib/api";
import { contextString } from "@/lib/event-workspace";
import {
  directionLabelHe,
  eventTitle,
  formatDurationHe,
  payloadNumber,
  payloadString,
} from "@/lib/event-timeline";
import {
  confirmReasonHe,
  formatDateTime,
  objectClassHe,
  operatorLabelHe,
  scenarioIdHe,
  severityHe,
} from "@/lib/format";
import { feedSeverityLabel } from "@/lib/live-intelligence";
import type { EventItem } from "@/lib/types";
import { useAuth } from "@/providers/AuthProvider";
import { useCatalog } from "@/providers/CatalogProvider";

type Props = {
  eventId: string;
  onBack: () => void;
  onOpenLive: (cameraId: string) => void;
};

function Row({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3 text-[13px]">
      <dt className="text-ink-faint">{label}</dt>
      <dd className="min-w-0 truncate text-end text-ink">{value}</dd>
    </div>
  );
}

/** Evidence only — no claim, assign, resolve, or operator notes. */
export function AlertEvidencePanel({ eventId, onBack, onOpenLive }: Props) {
  const { token } = useAuth();
  const { cameraName, zoneName, lineName, ruleName, ruleNames } = useCatalog();
  const [event, setEvent] = useState<EventItem | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [snapshotUrl, setSnapshotUrl] = useState<string | null>(null);
  const [clipUrl, setClipUrl] = useState<string | null>(null);
  const [clipError, setClipError] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    setEvent(null);
    setError(null);
    setPlaying(false);
    setClipUrl(null);
    setClipError(null);
    (async () => {
      try {
        const row = await api.events.get(token, eventId);
        if (!cancelled) setEvent(row);
      } catch {
        if (!cancelled) setError(t("errorLoad"));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [token, eventId]);

  useEffect(() => {
    if (!token || !event?.has_snapshot) {
      setSnapshotUrl(null);
      return;
    }
    let url: string | null = null;
    let cancelled = false;
    (async () => {
      try {
        const blob = await api.events.snapshotBlob(token, event.id);
        url = URL.createObjectURL(blob);
        if (!cancelled) setSnapshotUrl(url);
      } catch {
        if (!cancelled) setSnapshotUrl(null);
      }
    })();
    return () => {
      cancelled = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [token, event]);

  if (!event && !error) return <LoadingBlock />;
  if (error || !event) {
    return (
      <div className="p-3 text-[13px] text-ink-muted" dir="rtl">
        <button type="button" onClick={onBack} className="mb-2 text-accent">
          {t("liBackToFeed")}
        </button>
        <p>{error ?? t("errorLoad")}</p>
      </div>
    );
  }

  const payload = event.payload ?? {};
  const title = eventTitle(event, objectClassHe(event.object_class));
  const scenarioRaw =
    contextString(event, "scenario_label_he") ??
    contextString(event, "scenario_id") ??
    payloadString(payload, "scenario_id");
  const scenario = operatorLabelHe(scenarioRaw, scenarioIdHe);
  const historicalRule = contextString(event, "rule_name") ?? payloadString(payload, "rule_name");
  const ruleLabel = historicalRule ?? ruleName(event.rule_id);
  const lineId = payloadString(payload, "line_id") ?? contextString(event, "line_id");
  const direction = payloadString(payload, "direction") ?? contextString(event, "direction");
  const geometry =
    contextString(event, "zone_name") ??
    contextString(event, "line_name") ??
    (event.zone_id ? zoneName(event.zone_id) : null) ??
    (lineId ? lineName(lineId) : null);
  const dirLabel =
    (lineId && direction ? ruleNames.directionLabel?.(lineId, direction) : null) ||
    directionLabelHe(direction);
  const confirmation = operatorLabelHe(
    contextString(event, "confirmation_reason") ??
      contextString(event, "confirm_reason") ??
      payloadString(payload, "confirmation_reason"),
    confirmReasonHe,
  );
  const duration = payloadNumber(payload, "duration_seconds");

  const loadClip = async () => {
    if (!token || clipUrl) {
      setPlaying(true);
      return;
    }
    try {
      const blob = await api.events.clipBlob(token, event.id);
      setClipUrl(URL.createObjectURL(blob));
      setPlaying(true);
    } catch {
      setClipError(t("liNoClip"));
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col overflow-y-auto" data-testid="alert-evidence" dir="rtl">
      <div className="cc-toolbar flex items-center gap-2 px-2.5 py-2">
        <button type="button" data-testid="alert-evidence-back" onClick={onBack} className="text-[13px] text-accent">
          {t("liBackToFeed")}
        </button>
        <button
          type="button"
          data-testid="alert-open-live"
          onClick={() => onOpenLive(event.camera_id)}
          className="ms-auto rounded-sm border border-border px-2 py-1 text-[13px] text-ink"
        >
          {t("liOpenLive")}
        </button>
      </div>
      <div className="space-y-2 p-2">
        <h2 className="text-[15px] font-semibold text-ink">{title}</h2>
        <p className="text-[12px] text-ink-faint">{t("liSnapshotNotLive")}</p>
        <div className="relative bg-black" dir="ltr">
          {playing && clipUrl ? (
            <video
              src={clipUrl}
              controls
              autoPlay
              playsInline
              className="max-h-64 w-full object-contain"
              data-testid="alert-clip"
            />
          ) : snapshotUrl ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={snapshotUrl} alt="" className="max-h-64 w-full object-contain" />
          ) : (
            <EventThumbnail
              token={token}
              eventId={event.id}
              hasSnapshot={Boolean(event.has_snapshot)}
              className="flex h-40 w-full items-center justify-center bg-black"
            />
          )}
          {event.has_clip && !playing ? (
            <button
              type="button"
              data-testid="alert-play-clip"
              onClick={() => void loadClip()}
              className="absolute inset-0 flex items-center justify-center bg-black/30"
              aria-label={t("playClip")}
            >
              <Play className="h-8 w-8 text-ink" aria-hidden />
            </button>
          ) : null}
        </div>
        {!event.has_clip ? <p className="text-[12px] text-ink-muted">{t("liNoClip")}</p> : null}
        {clipError ? <p className="text-[12px] text-warning">{clipError}</p> : null}
        <dl className="space-y-1.5 border border-border bg-surface px-2.5 py-2">
          <Row label={t("eventCamera")} value={cameraName(event.camera_id)} />
          <Row label={t("eventWhen")} value={formatDateTime(event.started_at || event.created_at)} />
          {event.object_class ? <Row label={t("eventObject")} value={objectClassHe(event.object_class)} /> : null}
          {scenario ? <Row label={t("eventScenario")} value={scenario} /> : null}
          {ruleLabel && ruleLabel !== "—" ? <Row label={t("historicalRuleName")} value={ruleLabel} /> : null}
          {geometry && geometry !== "—" ? <Row label={t("eventGeometry")} value={geometry} /> : null}
          {dirLabel ? <Row label={t("eventDirection")} value={dirLabel} /> : null}
          {duration != null ? <Row label={t("duration")} value={formatDurationHe(duration)} /> : null}
          <Row label={t("severity")} value={severityHe(event.severity) || feedSeverityLabel(event.severity)} />
          {confirmation ? <Row label={t("eventConfirmationReason")} value={confirmation} /> : null}
          {event.message_he ? <Row label={t("eventExplanation")} value={event.message_he} /> : null}
        </dl>
      </div>
    </div>
  );
}
