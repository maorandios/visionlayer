"use client";

import { ArrowRight, ChevronLeft, ChevronRight, Layers, Maximize2, Minimize2, Scan } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { VideoWallTile } from "@/components/control/VideoWallTile";
import { t } from "@/i18n/he";
import { isFreshLive } from "@/lib/live-intelligence";
import { pointsToSvgPath, type Point } from "@/lib/polygon";
import type { Camera, Line, LiveStatus, Zone } from "@/lib/types";
import { layoutCellCount, layoutGridClass, type VideoWallLayout } from "@/lib/workspace-prefs";

const W = 640;
const H = 360;

export type GridLayout = Extract<VideoWallLayout, "2x2" | "3x3" | "4x4">;
export type WorkspaceMode = "overview" | "focus";

export type CameraAvailability = {
  enabled: boolean;
  connection: string | null;
  running: boolean;
  frameAgeSec: number | null;
  probe: "ok" | "failed";
};

type Props = {
  cameras: Camera[];
  selectedId: string | null;
  availability: Record<string, CameraAvailability>;
  geom: Record<string, { zones: Zone[]; lines: Line[] }>;
  pinned: string[];
  mode: WorkspaceMode;
  layout: GridLayout;
  page: number;
  pageCount: number;
  liveStatus: LiveStatus | null;
  frameUrl: string | null;
  detectionsOn: boolean;
  spatialOn: boolean;
  onOpen: (id: string) => void;
  onBack: () => void;
  onLayout: (layout: GridLayout) => void;
  onPage: (page: number) => void;
  onTogglePin: (id: string) => void;
  onToggleDetections: () => void;
  onToggleSpatial: () => void;
};

const LAYOUTS: { id: GridLayout; label: string }[] = [
  { id: "2x2", label: "2×2" },
  { id: "3x3", label: "3×3" },
  { id: "4x4", label: "4×4" },
];

function playerLabel(
  camera: Camera,
  live: LiveStatus | null,
  frameUrl: string | null,
  row: CameraAvailability | undefined,
): { live: boolean; label: string } {
  if (!camera.enabled) return { live: false, label: t("liveStateDisabled") };
  if (isFreshLive(live, Boolean(frameUrl))) return { live: true, label: t("x2Live") };
  const state = live?.connection_state ?? row?.connection;
  if (state === "connecting" || state === "reconnecting") {
    return { live: false, label: state === "reconnecting" ? t("liveStateReconnecting") : t("liveStateConnecting") };
  }
  if (frameUrl) return { live: false, label: t("x2Stale") };
  if (live?.last_error?.message_he) return { live: false, label: live.last_error.message_he };
  return { live: false, label: t("x2NoVideo") };
}

function rowIsFresh(row: CameraAvailability | undefined): boolean {
  if (!row?.enabled) return false;
  return isFreshLive(
    { running: row.running, connection_state: row.connection ?? "", frame_age_sec: row.frameAgeSec },
    row.frameAgeSec != null,
  );
}

function aggregateStatus(cameras: Camera[], availability: Record<string, CameraAvailability>): string {
  let live = 0;
  let off = 0;
  let quiet = 0;
  for (const camera of cameras) {
    if (!camera.enabled) {
      off += 1;
      continue;
    }
    if (rowIsFresh(availability[camera.id])) live += 1;
    else quiet += 1;
  }
  const parts: string[] = [];
  if (live) parts.push(`${live} ${t("x2OnAir")}`);
  if (off) parts.push(`${off} ${off === 1 ? t("x2OffShort") : "כבויות"}`);
  if (quiet) parts.push(`${quiet} ${t("x2NoVideoShort")}`);
  return parts.join(" · ") || t("x2NoLive");
}

/** Persistent toolbar plus either the camera grid or one focused camera. */
export function ExperienceStage(props: Props) {
  const stageRef = useRef<HTMLDivElement>(null);
  const [fullscreen, setFullscreen] = useState(false);
  const camera = props.cameras.find((item) => item.id === props.selectedId) ?? null;
  const focus = props.mode === "focus" && camera != null;
  const status = camera ? playerLabel(camera, props.liveStatus, props.frameUrl, props.availability[camera.id]) : null;
  const zones = camera ? props.geom[camera.id]?.zones ?? [] : [];
  const lines = camera ? props.geom[camera.id]?.lines ?? [] : [];
  const slots = layoutCellCount(props.layout);
  const pageCameras = props.cameras.slice(props.page * slots, props.page * slots + slots);
  const emptySlots = Math.max(0, slots - pageCameras.length);

  useEffect(() => {
    const onChange = () => setFullscreen(Boolean(document.fullscreenElement));
    document.addEventListener("fullscreenchange", onChange);
    return () => document.removeEventListener("fullscreenchange", onChange);
  }, []);

  const toggleFullscreen = () => {
    const node = stageRef.current;
    if (!node) return;
    if (document.fullscreenElement) void document.exitFullscreen();
    else void node.requestFullscreen();
  };

  return (
    <section className="flex h-full min-h-0 min-w-0 flex-col" data-testid="video-wall">
      <div
        className="flex h-12 shrink-0 items-center gap-3"
        data-testid="camera-toolbar"
        dir="rtl"
      >
        {focus ? (
          <button
            type="button"
            data-testid="back-to-cameras"
            onClick={props.onBack}
            className="inline-flex shrink-0 items-center gap-1 rounded-[10px] px-2 py-1 text-[13px] text-accent hover:bg-white/5"
          >
            <ArrowRight className="h-4 w-4" aria-hidden />
            {t("x2BackAll")}
          </button>
        ) : null}
        <div className="min-w-0">
          <p className="truncate text-[15px] font-medium text-ink" data-testid="workspace-title">
            {focus ? camera.name : t("x2AllCameras")}
          </p>
        </div>
        {focus && status?.live ? (
          <span className="inline-flex shrink-0 items-center gap-1 text-[12px] font-medium text-accent" data-testid="player-live">
            <span className="h-1.5 w-1.5 rounded-full bg-accent" aria-hidden />
            {t("x2Live")}
          </span>
        ) : (
          <span className="truncate text-[12px] text-ink-muted" data-testid="workspace-status">
            {focus ? status?.label : aggregateStatus(props.cameras, props.availability)}
          </span>
        )}
        <div className="ms-auto flex shrink-0 items-center gap-1">
          {props.pageCount > 1 && !focus ? (
            <span className="me-1 inline-flex items-center gap-0.5 text-[12px] text-ink-muted">
              <button
                type="button"
                aria-label={t("x2PrevPage")}
                disabled={props.page <= 0}
                onClick={() => props.onPage(props.page - 1)}
                className="rounded-md p-1 hover:text-ink disabled:opacity-30"
              >
                <ChevronRight className="h-4 w-4" aria-hidden />
              </button>
              <span className="tabular-nums" dir="ltr" data-testid="camera-page">
                {props.page + 1}/{props.pageCount}
              </span>
              <button
                type="button"
                aria-label={t("x2NextPage")}
                disabled={props.page >= props.pageCount - 1}
                onClick={() => props.onPage(props.page + 1)}
                className="rounded-md p-1 hover:text-ink disabled:opacity-30"
              >
                <ChevronLeft className="h-4 w-4" aria-hidden />
              </button>
            </span>
          ) : null}
          {LAYOUTS.map((option) => (
            <button
              key={option.id}
              type="button"
              data-testid={`wall-layout-${option.id}`}
              aria-pressed={props.layout === option.id}
              onClick={() => props.onLayout(option.id)}
              className={`vl-motion min-h-8 rounded-md px-2 text-[13px] ${
                props.layout === option.id ? "text-accent" : "text-ink-muted hover:text-ink"
              }`}
            >
              {option.label}
            </button>
          ))}
          <button
            type="button"
            aria-pressed={props.detectionsOn}
            onClick={props.onToggleDetections}
            className={`vl-motion inline-flex items-center gap-1 rounded-md px-2 py-1 text-[13px] ${
              props.detectionsOn ? "text-accent" : "text-ink-muted hover:text-ink"
            }`}
          >
            <Scan className="h-4 w-4" aria-hidden />
            <span className="hidden lg:inline">{t("x2Detections")}</span>
          </button>
          <button
            type="button"
            data-testid="spatial-overlays"
            aria-pressed={props.spatialOn}
            onClick={props.onToggleSpatial}
            className={`vl-motion inline-flex items-center gap-1 rounded-md px-2 py-1 text-[13px] ${
              props.spatialOn ? "text-accent" : "text-ink-muted hover:text-ink"
            }`}
          >
            <Layers className="h-4 w-4" aria-hidden />
            <span className="hidden lg:inline">{t("liOverlays")}</span>
          </button>
          <button
            type="button"
            onClick={toggleFullscreen}
            aria-label={fullscreen ? t("x2ExitFullscreen") : t("x2Fullscreen")}
            className="rounded-md p-1.5 text-ink-muted hover:text-accent"
          >
            {fullscreen ? <Minimize2 className="h-4 w-4" aria-hidden /> : <Maximize2 className="h-4 w-4" aria-hidden />}
          </button>
        </div>
      </div>

      <div
        key={focus ? "focus" : "overview"}
        ref={stageRef}
        className="x2-mode relative min-h-0 flex-1 overflow-hidden rounded-[12px] bg-[#101213]"
        dir="ltr"
      >
        {focus && camera ? (
          <>
            {props.frameUrl ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img key={camera.id} src={props.frameUrl} alt="" className="absolute inset-0 h-full w-full object-contain" />
            ) : (
              <div className="absolute inset-0 flex items-center justify-center px-6 text-center text-[13px] text-ink-faint">
                {status?.label ?? t("x2NoVideo")}
              </div>
            )}
            {props.spatialOn && props.frameUrl ? (
              <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="xMidYMid meet" className="pointer-events-none absolute inset-0 h-full w-full" aria-hidden>
                {zones.map((zone) => (
                  <path key={zone.id} d={pointsToSvgPath(zone.points as Point[], W, H)} fill="rgba(88,197,166,0.12)" stroke="#58C5A6" strokeWidth={2} />
                ))}
                {lines.map((line) => {
                  const a = line.points?.[0];
                  const b = line.points?.[1];
                  if (!a || !b) return null;
                  return <line key={line.id} x1={a[0] * W} y1={a[1] * H} x2={b[0] * W} y2={b[1] * H} stroke="#58C5A6" strokeWidth={2} />;
                })}
              </svg>
            ) : null}
          </>
        ) : (
          <div className={`grid h-full min-h-0 gap-3 p-1 ${layoutGridClass(props.layout)}`} dir="rtl">
            {pageCameras.map((item) => (
              <VideoWallTile
                key={item.id}
                camera={item}
                selected={item.id === props.selectedId}
                pinned={props.pinned.includes(item.id)}
                showSpatial={props.spatialOn}
                overlay={props.detectionsOn}
                zones={props.geom[item.id]?.zones ?? []}
                lines={props.geom[item.id]?.lines ?? []}
                onSelect={() => props.onOpen(item.id)}
                onEnlarge={() => props.onOpen(item.id)}
                onTogglePin={() => props.onTogglePin(item.id)}
              />
            ))}
            {Array.from({ length: emptySlots }).map((_, index) => (
              <div key={`empty-${index}`} className="min-h-0 min-w-0" aria-hidden />
            ))}
          </div>
        )}
      </div>
    </section>
  );
}
