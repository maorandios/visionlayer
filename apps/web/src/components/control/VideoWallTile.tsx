"use client";

import { Camera as CameraIcon, Pin } from "lucide-react";
import { memo } from "react";
import { useSnapshotUrl } from "@/components/rules/wizard/CameraSnapshot";
import { t } from "@/i18n/he";
import {
  cameraUiStatusLabelHe,
  resolveCameraUiStatus,
  type CameraUiStatus,
} from "@/lib/camera-status";
import { isFreshLive } from "@/lib/live-intelligence";
import { LIVE_FRAME_POLL_MS } from "@/lib/live-camera";
import { pointsToSvgPath, type Point } from "@/lib/polygon";
import type { Camera, Line, Zone } from "@/lib/types";
import { useLiveCamera } from "@/lib/use-live-camera";

const W = 640;
const H = 360;

type Props = {
  camera: Camera;
  selected?: boolean;
  pinned?: boolean;
  alertSeverity?: "critical" | "warning" | "info" | null;
  alertReason?: string | null;
  enlarged?: boolean;
  /** Burn detection boxes into the preview. Does not stop analysis. */
  overlay?: boolean;
  showSpatial?: boolean;
  zones?: Zone[];
  lines?: Line[];
  onSelect: () => void;
  onEnlarge: () => void;
  onTogglePin: () => void;
};

function statusDot(ui: CameraUiStatus): string {
  if (ui === "disabled") return "bg-ink-faint";
  if (ui === "online") return "bg-success";
  if (ui === "connecting" || ui === "ai_unavailable") return "bg-warning";
  return "bg-danger";
}

function VideoWallTileInner({
  camera,
  selected,
  pinned,
  alertSeverity,
  alertReason,
  enlarged,
  overlay = true,
  showSpatial,
  zones = [],
  lines = [],
  onSelect,
  onEnlarge,
  onTogglePin,
}: Props) {
  const live = useLiveCamera(
    camera.enabled ? camera.id : null,
    overlay,
    enlarged ? LIVE_FRAME_POLL_MS : 1000,
  );
  const fresh = isFreshLive(live.status, Boolean(live.frameUrl));
  const snapshot = useSnapshotUrl(camera.enabled && !live.frameUrl ? camera.id : null);
  const url = live.frameUrl || snapshot;
  const ui = resolveCameraUiStatus({
    enabled: camera.enabled,
    status: live.status?.connection_state ?? camera.status,
    hasVideo: Boolean(url),
    aiAvailable: live.status ? live.status.running : true,
  });
  const showVideo = Boolean(url) && ui !== "disabled" && ui !== "offline" && ui !== "source_error";
  const strip =
    alertSeverity === "critical"
      ? "bg-danger"
      : alertSeverity === "warning"
        ? "bg-warning"
        : alertSeverity === "info"
          ? "bg-[color:var(--color-info)]"
          : null;

  return (
    <div
      data-testid="video-wall-tile"
      data-camera-id={camera.id}
      data-selected={selected ? "true" : "false"}
      data-pinned={pinned ? "true" : "false"}
      className={`group relative flex min-h-0 min-w-0 flex-col overflow-hidden rounded-[10px] bg-[#101213] ${
        selected ? "shadow-[inset_0_0_0_2px_#58C5A6]" : ""
      }`}
    >
      {strip ? <span className={`absolute inset-x-0 top-0 z-10 h-0.5 ${strip}`} aria-hidden /> : null}
      <button
        type="button"
        className="relative min-h-0 flex-1 bg-black text-start"
        dir="ltr"
        onClick={onSelect}
        onDoubleClick={(event) => {
          event.preventDefault();
          onEnlarge();
        }}
        aria-pressed={selected}
      >
        {showVideo ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={url!} alt="" className="absolute inset-0 h-full w-full object-contain" />
        ) : (
          <div className="absolute inset-0 flex items-center justify-center text-ink-faint">
            <CameraIcon className="h-6 w-6" strokeWidth={1.5} aria-hidden />
          </div>
        )}
        {showSpatial && showVideo ? (
          <svg
            viewBox={`0 0 ${W} ${H}`}
            preserveAspectRatio="xMidYMid meet"
            className="pointer-events-none absolute inset-0 h-full w-full"
            aria-hidden
          >
            {zones.map((zone) => (
              <path
                key={zone.id}
                d={pointsToSvgPath(zone.points as Point[], W, H)}
                fill="rgba(62,119,114,0.12)"
                stroke="#3E7772"
                strokeWidth={2}
              />
            ))}
            {lines.map((line) => {
              const a = line.points?.[0];
              const b = line.points?.[1];
              if (!a || !b) return null;
              return (
                <line
                  key={line.id}
                  x1={a[0] * W}
                  y1={a[1] * H}
                  x2={b[0] * W}
                  y2={b[1] * H}
                  stroke="#E53935"
                  strokeWidth={2}
                />
              );
            })}
          </svg>
        ) : null}
      </button>
      {alertReason ? (
        <div className="truncate border-t border-border bg-toolbar px-2 py-0.5 text-[12px] text-ink" title={alertReason}>
          {alertReason}
        </div>
      ) : null}
      <div className="pointer-events-none absolute inset-x-0 bottom-0 z-10 flex items-center gap-1.5 bg-gradient-to-t from-black/75 to-transparent px-2 pb-1.5 pt-6">
        <span className="min-w-0 flex-1 truncate text-[13px] font-medium text-white">{camera.name}</span>
        <span className={`inline-flex shrink-0 items-center gap-1.5 text-[12px] ${fresh ? "text-accent" : "text-white/75"}`}>
          <span className={`h-1.5 w-1.5 rounded-full ${fresh ? "bg-accent" : statusDot(ui)}`} aria-hidden />
          {fresh ? t("x2Live") : ui === "online" ? t("x2Stale") : cameraUiStatusLabelHe(ui)}
        </span>
        <button
          type="button"
          data-testid="wall-pin"
          aria-pressed={pinned}
          aria-label={pinned ? t("liUnpin") : t("liPin")}
          title={pinned ? t("liUnpin") : t("liPin")}
          onClick={onTogglePin}
          className={`pointer-events-auto rounded-sm p-1 ${pinned ? "text-accent" : "text-white/70 hover:text-white"}`}
        >
          <Pin className="h-3.5 w-3.5" aria-hidden />
        </button>
      </div>
    </div>
  );
}

export const VideoWallTile = memo(VideoWallTileInner);
