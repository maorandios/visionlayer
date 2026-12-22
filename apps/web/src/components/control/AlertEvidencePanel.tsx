"use client";

import { Maximize2, Pause, Play } from "lucide-react";
import { useEffect, useRef, useState } from "react";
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
import { evidencePlayable, evidenceStatusMessage } from "@/lib/evidence-status";
import { feedSeverityLabel } from "@/lib/live-intelligence";
import type { EventEvidence, EventItem } from "@/lib/types";
import { useAuth } from "@/providers/AuthProvider";
import { useCatalog } from "@/providers/CatalogProvider";
import { useEvents } from "@/providers/EventsProvider";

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
  const { token, user } = useAuth();
  const { cameraName, zoneName, lineName, ruleName, ruleNames } = useCatalog();
  const { subscribeRealtime } = useEvents();
  const [event, setEvent] = useState<EventItem | null>(null);
  const [evidence, setEvidence] = useState<EventEvidence | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [snapshotUrl, setSnapshotUrl] = useState<string | null>(null);
  const [clipUrl, setClipUrl] = useState<string | null>(null);
  const [clipError, setClipError] = useState<string | null>(null);
  const [playing, setPlaying] = useState(false);
  const [paused, setPaused] = useState(true);
  const [current, setCurrent] = useState(0);
  const [duration, setDuration] = useState(0);
  const [speed, setSpeed] = useState(1);
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const stageRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    setEvent(null);
    setEvidence(null);
    setError(null);
    setPlaying(false);
    setClipUrl(null);
    setClipError(null);
    const load = async () => {
      try {
        const row = await api.events.get(token, eventId);
        if (!cancelled) setEvent(row);
        try {
          const meta = await api.events.evidence(token, eventId);
          if (!cancelled) setEvidence(meta);
        } catch {
          if (!cancelled) setEvidence(null);
        }
      } catch {
        if (!cancelled) setError(t("errorLoad"));
      }
    };
    void load();
    const timer = window.setInterval(() => {
      void load();
    }, 2000);
    const unsub = subscribeRealtime((msg) => {
      if ((msg.type === "event.updated" || msg.type === "event.created") && msg.event?.id === eventId) {
        void load();
      }
    });
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      unsub();
    };
  }, [token, eventId, subscribeRealtime]);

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
  }, [token, event?.id, event?.has_snapshot]);

  useEffect(() => {
    return () => {
      if (clipUrl) URL.revokeObjectURL(clipUrl);
    };
  }, [clipUrl]);

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    video.playbackRate = speed;
  }, [speed, clipUrl, playing]);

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
  const durationSec = payloadNumber(payload, "duration_seconds");
  const clipReady = evidencePlayable(evidence, event);
  const note = evidenceStatusMessage(evidence, event);
  const marker = evidence?.event_marker_sec ?? null;
  const canDownload = Boolean(user && ["admin", "supervisor", "operator"].includes(user.role) && clipReady);

  const loadClip = async () => {
    if (!token) return;
    if (clipUrl) {
      setPlaying(true);
      return;
    }
    try {
      const blob = await api.events.clipBlob(token, event.id);
      setClipUrl(URL.createObjectURL(blob));
      setPlaying(true);
      setClipError(null);
    } catch {
      setClipError(evidenceStatusMessage(evidence, event) ?? t("liEvidenceFailed"));
    }
  };

  const togglePlay = () => {
    const video = videoRef.current;
    if (!video) return;
    if (video.paused) void video.play();
    else video.pause();
  };

  const downloadClip = async () => {
    if (!token || !canDownload) return;
    const blob = await api.events.clipDownload(token, event.id);
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${event.id}.mp4`;
    link.click();
    URL.revokeObjectURL(url);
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
        <p className="text-[12px] text-ink-faint">{playing ? t("liEvidenceHistorical") : t("liSnapshotNotLive")}</p>
        <div ref={stageRef} className="relative bg-black" dir="ltr">
          {playing && clipUrl ? (
            <video
              ref={videoRef}
              src={clipUrl}
              autoPlay
              playsInline
              className="max-h-64 w-full object-contain"
              data-testid="alert-clip"
              onPlay={() => setPaused(false)}
              onPause={() => setPaused(true)}
              onTimeUpdate={(ev) => setCurrent(ev.currentTarget.currentTime)}
              onLoadedMetadata={(ev) => setDuration(ev.currentTarget.duration || 0)}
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
          {clipReady && !playing ? (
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
        {playing && clipUrl ? (
          <div className="space-y-1.5 border border-border bg-surface px-2 py-2" dir="ltr" data-testid="alert-clip-controls">
            <div className="relative h-2">
              <input
                type="range"
                min={0}
                max={duration || 0}
                step={0.05}
                value={Math.min(current, duration || 0)}
                aria-label="seek"
                data-testid="alert-clip-seek"
                className="w-full"
                onChange={(ev) => {
                  const next = Number(ev.target.value);
                  if (videoRef.current) videoRef.current.currentTime = next;
                  setCurrent(next);
                }}
              />
              {marker != null && duration > 0 ? (
                <span
                  data-testid="alert-event-marker"
                  title={t("liEvidenceMarker")}
                  className="pointer-events-none absolute top-0 h-2 w-0.5 bg-warning"
                  style={{ left: `${Math.min(100, Math.max(0, (marker / duration) * 100))}%` }}
                />
              ) : null}
            </div>
            <div className="flex flex-wrap items-center gap-2 text-[12px] text-ink">
              <button type="button" data-testid="alert-clip-play" onClick={togglePlay} className="rounded-sm border border-border px-2 py-1">
                {paused ? <Play className="h-3.5 w-3.5" /> : <Pause className="h-3.5 w-3.5" />}
              </button>
              <label className="flex items-center gap-1">
                {t("liPlaybackSpeed")}
                <select
                  data-testid="alert-clip-speed"
                  value={speed}
                  onChange={(ev) => setSpeed(Number(ev.target.value))}
                  className="border border-border bg-canvas px-1 py-0.5"
                >
                  <option value={0.5}>0.5x</option>
                  <option value={1}>1x</option>
                  <option value={1.5}>1.5x</option>
                  <option value={2}>2x</option>
                </select>
              </label>
              <button
                type="button"
                data-testid="alert-clip-fullscreen"
                onClick={() => void stageRef.current?.requestFullscreen?.()}
                className="rounded-sm border border-border px-2 py-1"
              >
                <Maximize2 className="h-3.5 w-3.5" />
              </button>
              {canDownload ? (
                <button type="button" data-testid="alert-clip-download" onClick={() => void downloadClip()} className="rounded-sm border border-border px-2 py-1">
                  {t("liDownloadClip")}
                </button>
              ) : null}
              {marker != null ? (
                <span className="text-ink-faint" dir="rtl">
                  {t("liEvidenceMarker")}: {marker.toFixed(1)}s
                </span>
              ) : null}
            </div>
          </div>
        ) : null}
        {note ? (
          <p className="text-[12px] text-warning" data-testid="alert-evidence-status">
            {note}
          </p>
        ) : null}
        {clipError ? <p className="text-[12px] text-warning">{clipError}</p> : null}
        <dl className="space-y-1.5 border border-border bg-surface px-2.5 py-2">
          <Row label={t("eventCamera")} value={cameraName(event.camera_id)} />
          <Row label={t("eventWhen")} value={formatDateTime(event.started_at || event.created_at)} />
          {event.object_class ? <Row label={t("eventObject")} value={objectClassHe(event.object_class)} /> : null}
          {scenario ? <Row label={t("eventScenario")} value={scenario} /> : null}
          {ruleLabel && ruleLabel !== "—" ? <Row label={t("historicalRuleName")} value={ruleLabel} /> : null}
          {geometry && geometry !== "—" ? <Row label={t("eventGeometry")} value={geometry} /> : null}
          {dirLabel ? <Row label={t("eventDirection")} value={dirLabel} /> : null}
          {durationSec != null ? <Row label={t("duration")} value={formatDurationHe(durationSec)} /> : null}
          <Row label={t("severity")} value={severityHe(event.severity) || feedSeverityLabel(event.severity)} />
          {confirmation ? <Row label={t("eventConfirmationReason")} value={confirmation} /> : null}
          {event.message_he ? <Row label={t("eventExplanation")} value={event.message_he} /> : null}
        </dl>
      </div>
    </div>
  );
}
