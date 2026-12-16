"use client";

import Link from "next/link";
import { Play } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/Button";
import { Chip } from "@/components/ui/Chip";
import { PageHeader } from "@/components/ui/PageHeader";
import { ErrorBlock, LoadingBlock } from "@/components/ui/StateBlock";
import { EventActivityHistory } from "@/components/events/EventActivityHistory";
import { EventResolveDialog } from "@/components/events/EventResolveDialog";
import { EventThumbnail } from "@/components/events/EventThumbnail";
import {
  directionLabelHe,
  eventTitle,
  formatDurationHe,
  payloadNumber,
  payloadString,
} from "@/lib/event-timeline";
import {
  canAssignRole,
  canReopenRole,
  contextString,
  dispositionHe,
  severityTone,
  stateTone,
} from "@/lib/event-workspace";
import {
  confirmReasonHe,
  formatDateTime,
  objectClassHe,
  operatorLabelHe,
  scenarioIdHe,
  severityHe,
  stateHe,
} from "@/lib/format";
import { ApiError, api } from "@/lib/api";
import type { EventActivityItem, EventItem, EventResolutionDisposition, User } from "@/lib/types";
import { useAuth } from "@/providers/AuthProvider";
import { useCatalog } from "@/providers/CatalogProvider";
import { useToast } from "@/providers/ToastProvider";
import { t } from "@/i18n/he";

function labReturnHref(event: EventItem, returnTo: string | null): string | null {
  if (returnTo && returnTo.startsWith("/dev/video-lab")) return returnTo;
  const payload = event.payload ?? {};
  const assetId = typeof payload.video_lab_asset_id === "string" ? payload.video_lab_asset_id : null;
  const runId =
    (typeof payload.video_lab_run_id === "string" ? payload.video_lab_run_id : null) ??
    (typeof payload.video_lab_job_id === "string" ? payload.video_lab_job_id : null);
  if (assetId && runId) {
    return `/dev/video-lab?asset=${encodeURIComponent(assetId)}&run=${encodeURIComponent(runId)}`;
  }
  if (payload.source === "development_video") {
    return "/dev/video-lab";
  }
  return null;
}

type Props = {
  eventId: string;
  /** Full page keeps PageHeader; panel is compact inside ops; workspace embeds in split view. */
  variant?: "page" | "panel" | "workspace";
  returnTo?: string | null;
  /** Override back label (camera ops: חזרה לאירועים). */
  backLabel?: string;
  onBack?: () => void;
  onEventChange?: (event: EventItem) => void;
};

/**
 * Event Detail — evidence + historical explanation + operator workflow (Phase 3.3.5D.2).
 * Viewing does not claim; claim is an explicit operator action.
 */
export function EventDetailView({
  eventId,
  variant = "page",
  returnTo = null,
  backLabel,
  onBack,
  onEventChange,
}: Props) {
  const { token, user, hub } = useAuth();
  const { cameraName, zoneName, lineName, ruleName, ruleNames } = useCatalog();
  const { showToast } = useToast();
  const [event, setEvent] = useState<EventItem | null>(null);
  const [activity, setActivity] = useState<EventActivityItem[]>([]);
  const [operators, setOperators] = useState<User[]>([]);
  const [loading, setLoading] = useState(true);
  const [activityLoading, setActivityLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [showTech, setShowTech] = useState(false);
  const [clipUrl, setClipUrl] = useState<string | null>(null);
  const [clipError, setClipError] = useState<string | null>(null);
  const [clipLoading, setClipLoading] = useState(false);
  const [playing, setPlaying] = useState(false);
  const [snapshotLargeUrl, setSnapshotLargeUrl] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [noteText, setNoteText] = useState("");
  const [resolveOpen, setResolveOpen] = useState(false);
  const [reopenReason, setReopenReason] = useState("");
  const [assignUserId, setAssignUserId] = useState("");

  const onEventChangeRef = useRef(onEventChange);
  useEffect(() => {
    onEventChangeRef.current = onEventChange;
  }, [onEventChange]);

  const load = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      const ev = await api.events.get(token, eventId);
      setEvent(ev);
    } catch (e) {
      setError(e instanceof Error ? e.message : t("errorLoad"));
    } finally {
      setLoading(false);
    }
  }, [token, eventId]);

  const loadActivity = useCallback(async () => {
    if (!token) return;
    setActivityLoading(true);
    try {
      setActivity(await api.events.activity(token, eventId));
    } catch {
      setActivity([]);
    } finally {
      setActivityLoading(false);
    }
  }, [token, eventId]);

  useEffect(() => {
    void load();
    void loadActivity();
  }, [load, loadActivity]);

  useEffect(() => {
    setPlaying(false);
    setClipUrl(null);
    setClipError(null);
    setNoteText("");
    setActionError(null);
    setReopenReason("");
    setResolveOpen(false);
  }, [eventId]);

  useEffect(() => {
    if (!token || !user || !canAssignRole(user.role)) {
      setOperators([]);
      return;
    }
    let cancelled = false;
    (async () => {
      try {
        const list = await api.users.list(token);
        if (!cancelled) setOperators(list);
      } catch {
        if (!cancelled) setOperators([]);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [token, user]);

  useEffect(() => {
    if (!token || !event?.has_snapshot) {
      setSnapshotLargeUrl(null);
      return;
    }
    let url: string | null = null;
    let cancelled = false;
    (async () => {
      try {
        const blob = await api.events.snapshotBlob(token, event.id);
        url = URL.createObjectURL(blob);
        if (!cancelled) setSnapshotLargeUrl(url);
      } catch {
        if (!cancelled) setSnapshotLargeUrl(null);
      }
    })();
    return () => {
      cancelled = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [token, event?.id, event?.has_snapshot]);

  async function loadClip() {
    if (!token || !event?.has_clip || clipUrl) {
      setPlaying(true);
      return;
    }
    setClipLoading(true);
    setClipError(null);
    try {
      const blob = await api.events.clipBlob(token, event.id);
      const url = URL.createObjectURL(blob);
      setClipUrl(url);
      setPlaying(true);
    } catch {
      setClipError(t("eventClipUnavailable"));
    } finally {
      setClipLoading(false);
    }
  }

  useEffect(() => {
    return () => {
      if (clipUrl) URL.revokeObjectURL(clipUrl);
    };
  }, [clipUrl]);

  async function withAction(fn: () => Promise<EventItem>) {
    if (!token || !event || pending) return;
    setPending(true);
    setActionError(null);
    try {
      const updated = await fn();
      setEvent(updated);
      onEventChangeRef.current?.(updated);
      await loadActivity();
    } catch (e) {
      const msg =
        e instanceof ApiError
          ? e.status === 409
            ? t("conflictRefresh")
            : e.status === 403
              ? t("actionUnauthorized")
              : e.message
          : e instanceof Error
            ? e.message
            : t("errorLoad");
      setActionError(msg);
      showToast(msg, 3200);
      await load();
      await loadActivity();
    } finally {
      setPending(false);
    }
  }

  if (loading) return <LoadingBlock />;
  if (error || !event) return <ErrorBlock message={error ?? t("errorLoad")} onRetry={load} />;

  const payload = event.payload ?? {};
  const context = event.context ?? {};
  const durationSec = payloadNumber(payload, "duration_seconds");
  const lineId =
    payloadString(payload, "line_id") ??
    (typeof context.line_id === "string" ? context.line_id : null);
  const direction =
    payloadString(payload, "direction") ??
    (typeof context.direction === "string" ? context.direction : null);
  const labBack = labReturnHref(event, returnTo);
  const historicalRule =
    contextString(event, "rule_name") ??
    (typeof payload.rule_name === "string" ? payload.rule_name : null);
  const ruleLabel = historicalRule ?? ruleName(event.rule_id);
  const scenarioRaw =
    contextString(event, "scenario_label_he") ??
    contextString(event, "scenario_id") ??
    (typeof payload.scenario_id === "string" ? payload.scenario_id : null);
  const scenarioLabel = operatorLabelHe(scenarioRaw, scenarioIdHe);
  const confirmationRaw =
    contextString(event, "confirmation_reason") ??
    contextString(event, "confirm_reason") ??
    payloadString(payload, "confirmation_reason");
  const confirmationReason = operatorLabelHe(confirmationRaw, confirmReasonHe);
  const geometryName =
    contextString(event, "zone_name") ??
    contextString(event, "line_name") ??
    (event.zone_id ? zoneName(event.zone_id) : null) ??
    (lineId ? lineName(lineId) : null);
  const isDevSource = Boolean(event.source_analysis_run_id);
  const title = eventTitle(event, objectClassHe(event.object_class));
  const when = formatDateTime(event.started_at);
  const zoneLabel = event.zone_id ? zoneName(event.zone_id) : null;
  const lineLabel = lineId ? lineName(lineId) : null;
  const dirLabel =
    (lineId && direction ? ruleNames.directionLabel?.(lineId, direction) : null) ||
    directionLabelHe(direction);
  const panel = variant === "panel" || variant === "workspace";
  const mediaClass = `w-full rounded-lg border border-border bg-black object-contain ${panel ? "max-h-56" : "max-h-[28rem]"}`;
  const resolvedBackLabel =
    backLabel ??
    (labBack
      ? labBack.includes("run=")
        ? t("backToVideoLabRun")
        : t("backToVideoLab")
      : t("backToEvents"));
  const backHref = labBack ?? "/events";
  const showDev = hub?.features?.video_lab === true || isDevSource;
  const role = user?.role ?? "";
  const canAssign = canAssignRole(role);
  const canReopen = canReopenRole(role);
  const operatorLabel = (id: string | null | undefined) => {
    if (!id) return t("unassigned");
    const found = operators.find((o) => o.id === id);
    return found?.username ?? id;
  };

  const isNewLike = event.state === "new" || event.state === "acknowledged";
  const isInProgress = event.state === "in_progress";
  const isResolved = event.state === "resolved";

  return (
    <div
      className={
        variant === "workspace"
          ? "space-y-3 pb-2"
          : panel
            ? "space-y-3 pb-2"
            : "mx-auto max-w-lg space-y-4 pb-4 md:pb-0"
      }
      data-testid="event-detail"
    >
      {variant === "page" ? (
        <PageHeader title={t("eventDetail")} backHref={backHref} backLabel={resolvedBackLabel} />
      ) : null}
      {variant === "workspace" && onBack ? (
        <button
          type="button"
          className="text-sm text-ink-muted hover:text-ink md:hidden"
          onClick={onBack}
          data-testid="event-detail-mobile-back"
        >
          {t("eventBackToQueue")}
        </button>
      ) : null}

      <div className="space-y-1">
        <h2 className={`font-semibold text-ink ${panel ? "text-base" : "text-lg"}`}>{title}</h2>
        <p className="text-sm text-ink-muted">{when}</p>
        <div className="flex flex-wrap gap-1.5">
          <Chip tone={severityTone(event.severity)}>{severityHe(event.severity)}</Chip>
          <Chip tone={stateTone(event.state)}>{stateHe(event.state)}</Chip>
          {isDevSource ? <Chip tone="dashed">{t("devSourceBadge")}</Chip> : null}
        </div>
        {event.state === "acknowledged" ? (
          <p className="text-xs text-ink-faint">{t("legacyAcknowledgedHint")}</p>
        ) : null}
        <p className="text-xs text-ink-faint">{t("noThreatUntilClassified")}</p>
      </div>

      {/* A. Evidence */}
      <div data-testid="event-media">
        {playing && clipUrl ? (
          <video
            key={clipUrl}
            src={clipUrl}
            poster={snapshotLargeUrl ?? undefined}
            controls
            playsInline
            autoPlay
            muted={false}
            preload="metadata"
            className={mediaClass}
            data-testid="event-clip-player"
          >
            <source src={clipUrl} type="video/mp4" />
          </video>
        ) : snapshotLargeUrl || event.has_snapshot ? (
          <div className="relative">
            {snapshotLargeUrl ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={snapshotLargeUrl} alt="" className={`${mediaClass} bg-muted`} />
            ) : (
              <EventThumbnail
                token={token}
                eventId={event.id}
                hasSnapshot
                className={`flex w-full items-center justify-center rounded-lg border border-border bg-muted ${
                  panel ? "h-40" : "h-56"
                }`}
              />
            )}
            {event.has_clip ? (
              <button
                type="button"
                onClick={() => void loadClip()}
                disabled={clipLoading}
                className="absolute inset-0 flex items-center justify-center bg-black/25 transition hover:bg-black/35"
                data-testid="event-play-clip"
                aria-label={t("playClip")}
              >
                <span className="flex h-14 w-14 items-center justify-center rounded-full bg-accent text-ink-on-accent shadow-float">
                  <Play className="ms-0.5 h-6 w-6" fill="currentColor" strokeWidth={0} />
                </span>
              </button>
            ) : null}
          </div>
        ) : event.has_clip ? (
          <Button variant="secondary" className="w-full" onClick={() => void loadClip()} disabled={clipLoading}>
            {clipLoading ? t("loading") : t("playClip")}
          </Button>
        ) : (
          <p className="rounded-lg border border-dashed border-border bg-muted/40 px-3 py-10 text-center text-sm text-ink-muted">
            {t("eventMediaUnavailable")}
          </p>
        )}
        {clipError ? <p className="mt-2 text-sm text-ink-muted">{clipError}</p> : null}
        {!event.has_clip ? (
          <p className="mt-2 text-xs text-ink-faint">{t("liveRecordingUnavailable")}</p>
        ) : null}
      </div>

      {/* B. Event explanation — prefer immutable historical context */}
      <div className="glass space-y-3 rounded-lg p-4" data-testid="event-explanation">
        <p className="text-xs font-medium text-ink-muted">{t("eventExplanation")}</p>
        <dl className="space-y-2.5 text-sm">
          {scenarioLabel ? <Row label={t("eventScenario")} value={scenarioLabel} /> : null}
          {!panel || variant === "workspace" ? (
            <Row label={t("eventCamera")} value={cameraName(event.camera_id)} />
          ) : null}
          {ruleLabel && ruleLabel !== "—" ? (
            <Row
              label={t("historicalRuleName")}
              value={
                event.rule_id && !historicalRule ? (
                  <Link
                    href={`/rules/${event.rule_id}`}
                    className="text-ink underline-offset-2 hover:underline"
                  >
                    {ruleLabel}
                  </Link>
                ) : (
                  ruleLabel
                )
              }
            />
          ) : null}
          <Row label={t("eventWhen")} value={when} />
          {event.object_class ? <Row label={t("eventObject")} value={objectClassHe(event.object_class)} /> : null}
          {geometryName && geometryName !== "—" ? (
            <Row label={t("eventGeometry")} value={geometryName} />
          ) : null}
          {zoneLabel && zoneLabel !== "—" && zoneLabel !== geometryName ? (
            <Row label={t("eventZone")} value={zoneLabel} />
          ) : null}
          {lineLabel && lineLabel !== "—" && lineLabel !== geometryName ? (
            <Row label={t("eventLine")} value={lineLabel} />
          ) : null}
          {dirLabel ? <Row label={t("eventDirection")} value={dirLabel} /> : null}
          {durationSec != null ? <Row label={t("duration")} value={formatDurationHe(durationSec)} /> : null}
          <Row label={t("severity")} value={severityHe(event.severity)} />
          {confirmationReason ? (
            <Row label={t("eventConfirmationReason")} value={confirmationReason} />
          ) : null}
          {(() => {
            const count = payloadNumber(payload, "count");
            if (count == null) return null;
            const threshold = payloadNumber(payload, "threshold");
            const isRunning = Boolean(payload.running_count) || event.type === "count_progress";
            return (
              <>
                <Row label={isRunning ? t("eventCountTotal") : t("eventCount")} value={String(count)} />
                {threshold != null && !isRunning ? (
                  <Row label={t("eventCountThreshold")} value={String(threshold)} />
                ) : null}
              </>
            );
          })()}
        </dl>
      </div>

      {/* C. Operator workflow */}
      <div className="glass space-y-3 rounded-lg p-4" data-testid="event-workflow">
        <p className="text-xs font-medium text-ink-muted">{t("workflowSection")}</p>
        <dl className="space-y-2.5 text-sm">
          <Row label={t("state")} value={stateHe(event.state)} />
          <Row label={t("assignedOperator")} value={operatorLabel(event.assigned_user_id)} />
          {isResolved ? (
            <>
              <Row label={t("dispositionLabel")} value={dispositionHe(event.resolution_disposition)} />
              <Row label={t("resolvedBy")} value={operatorLabel(event.resolved_by_user_id)} />
              <Row
                label={t("resolvedAt")}
                value={event.resolved_at ? formatDateTime(event.resolved_at) : "—"}
              />
              {event.resolution_reason ? (
                <Row label={t("resolveNote")} value={event.resolution_reason} />
              ) : null}
            </>
          ) : null}
        </dl>

        {actionError ? <p className="text-sm text-danger">{actionError}</p> : null}

        <div className="flex flex-col gap-2">
          {isNewLike ? (
            <Button
              onClick={() =>
                void withAction(() => api.events.claim(token!, event.id, event.revision ?? null))
              }
              disabled={pending}
              data-testid="event-claim"
            >
              {pending
                ? t("actionPending")
                : event.state === "acknowledged"
                  ? t("claimLegacyAck")
                  : t("claimEvent")}
            </Button>
          ) : null}

          {isInProgress ? (
            <>
              <div className="space-y-2">
                <textarea
                  className="min-h-[3.5rem] w-full rounded-md border border-border bg-surface px-3 py-2 text-sm text-ink"
                  placeholder={t("operatorNotePlaceholder")}
                  value={noteText}
                  onChange={(e) => setNoteText(e.target.value)}
                  data-testid="event-note-input"
                />
                <Button
                  variant="secondary"
                  disabled={pending || !noteText.trim()}
                  onClick={() =>
                    void withAction(async () => {
                      const updated = await api.events.addNote(
                        token!,
                        event.id,
                        noteText.trim(),
                        event.revision ?? null,
                      );
                      setNoteText("");
                      return updated;
                    })
                  }
                  data-testid="event-note-save"
                >
                  {t("saveNote")}
                </Button>
              </div>

              {canAssign && operators.length > 0 ? (
                <div className="flex flex-wrap items-end gap-2">
                  <label className="min-w-[10rem] flex-1 space-y-1 text-xs text-ink-muted">
                    <span>{t("assignOperator")}</span>
                    <select
                      className="h-9 w-full rounded-md border border-border bg-surface px-2 text-sm text-ink"
                      value={assignUserId}
                      onChange={(e) => setAssignUserId(e.target.value)}
                      data-testid="event-assign-select"
                    >
                      <option value="">—</option>
                      {operators.map((op) => (
                        <option key={op.id} value={op.id}>
                          {op.username}
                        </option>
                      ))}
                    </select>
                  </label>
                  <Button
                    variant="secondary"
                    disabled={pending || !assignUserId}
                    onClick={() =>
                      void withAction(() =>
                        api.events.assign(token!, event.id, {
                          assignee_user_id: assignUserId,
                          expected_revision: event.revision ?? null,
                        }),
                      )
                    }
                    data-testid="event-assign"
                  >
                    {t("assignOperator")}
                  </Button>
                </div>
              ) : null}

              <Button
                onClick={() => setResolveOpen(true)}
                disabled={pending}
                data-testid="event-resolve-open"
              >
                {t("resolveEvent")}
              </Button>
            </>
          ) : null}

          {isResolved && canReopen ? (
            <div className="space-y-2">
              <textarea
                className="min-h-[3rem] w-full rounded-md border border-border bg-surface px-3 py-2 text-sm text-ink"
                placeholder={t("reopenReason")}
                value={reopenReason}
                onChange={(e) => setReopenReason(e.target.value)}
                data-testid="event-reopen-reason"
              />
              <Button
                variant="secondary"
                disabled={pending || !reopenReason.trim()}
                onClick={() =>
                  void withAction(() =>
                    api.events.reopen(token!, event.id, reopenReason.trim(), event.revision ?? null),
                  )
                }
                data-testid="event-reopen"
              >
                {t("reopenEvent")}
              </Button>
            </div>
          ) : null}
        </div>
      </div>

      {/* D. Activity history */}
      <EventActivityHistory items={activity} loading={activityLoading} />

      {!panel && labBack?.includes("run=") ? (
        <Link href={labBack}>
          <Button variant="secondary" className="w-full">
            {t("backToVideoLabRun")}
          </Button>
        </Link>
      ) : null}

      {showDev ? (
        <details
          className="glass rounded-lg px-4 py-3"
          open={showTech}
          onToggle={(e) => setShowTech((e.target as HTMLDetailsElement).open)}
        >
          <summary className="cursor-pointer text-xs text-ink-muted">{t("technicalDetails")}</summary>
          <dl className="mt-3 space-y-2 text-xs">
            <Row label="event_id" value={event.id} mono />
            <Row label="camera_id" value={event.camera_id} mono />
            {event.rule_id ? <Row label="rule_id" value={event.rule_id} mono /> : null}
            {event.track_id != null ? <Row label="track_id" value={String(event.track_id)} mono /> : null}
            {event.confidence != null ? (
              <Row label={t("confidence")} value={event.confidence.toFixed(2)} mono />
            ) : null}
            {event.source_analysis_run_id ? (
              <Row label="analysis_run_id" value={event.source_analysis_run_id} mono />
            ) : null}
            <Row label="revision" value={String(event.revision ?? 1)} mono />
          </dl>
          <pre className="mt-3 overflow-x-auto rounded-xl bg-muted p-3 text-xs text-ink-muted" dir="ltr">
            {JSON.stringify({ context: event.context, payload: event.payload }, null, 2)}
          </pre>
        </details>
      ) : null}

      <EventResolveDialog
        open={resolveOpen}
        busy={pending}
        onCancel={() => setResolveOpen(false)}
        onConfirm={(disposition: EventResolutionDisposition, reason: string) => {
          void withAction(async () => {
            const updated = await api.events.resolve(token!, event.id, {
              disposition,
              reason: reason || null,
              expected_revision: event.revision ?? null,
            });
            setResolveOpen(false);
            return updated;
          });
        }}
      />
    </div>
  );
}

function Row({
  label,
  value,
  mono = false,
}: {
  label: string;
  value: React.ReactNode;
  mono?: boolean;
}) {
  return (
    <div className="flex justify-between gap-4">
      <dt className="shrink-0 text-ink-muted">{label}</dt>
      <dd
        className={`min-w-0 break-words text-end text-ink ${mono ? "font-mono text-xs" : ""}`}
        dir={mono ? "ltr" : undefined}
      >
        {value}
      </dd>
    </div>
  );
}
