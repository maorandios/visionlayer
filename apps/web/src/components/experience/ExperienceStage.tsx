"use client";

import { ArrowRight, ChevronLeft, ChevronRight, Layers, Maximize2, Minimize2, Scan } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { VideoWallTile } from "@/components/control/VideoWallTile";
import { ExperienceClock, useExperienceChrome } from "@/components/experience/ExperienceHeader";
import { t } from "@/i18n/he";
import { api } from "@/lib/api";
import { useAuth } from "@/providers/AuthProvider";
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
  editing?: boolean;
  onGeometryHost?: (node: HTMLDivElement | null) => void;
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

function StatusMenu({
  label,
  ok,
  cameras,
  empty,
  testId,
  onOpen,
}: {
  label: string;
  ok: boolean;
  cameras: Camera[];
  empty: string;
  testId: string;
  onOpen: (id: string) => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div className="relative">
      <button
        type="button"
        data-testid={testId}
        aria-expanded={open}
        onClick={() => setOpen((value) => !value)}
        className="inline-flex items-center gap-1.5 rounded-[6px] px-2.5 py-1.5 text-[12px] text-ink-faint hover:bg-[#1C2021]/60"
      >
        <span className="h-1.5 w-1.5 shrink-0 rounded-full" style={{ background: ok ? "#4CAF75" : "#EAA044" }} aria-hidden />
        {label}
      </button>
      {open ? (
        <>
          <button type="button" className="fixed inset-0 z-40 cursor-default" aria-label={t("close")} onClick={() => setOpen(false)} />
          <div className="absolute start-0 top-full z-50 mt-1 min-w-[12rem] rounded-lg border border-[#303637] bg-[#141718] py-1 text-[13px]" role="menu" dir="rtl">
            {cameras.length === 0 ? (
              <p className="px-3 py-2 text-ink-faint">{empty}</p>
            ) : (
              cameras.map((camera) => (
                <button
                  key={camera.id}
                  type="button"
                  className="block w-full truncate px-3 py-2 text-start text-ink-muted hover:bg-white/5 hover:text-ink"
                  onClick={() => {
                    setOpen(false);
                    onOpen(camera.id);
                  }}
                >
                  {camera.name}
                </button>
              ))
            )}
          </div>
        </>
      ) : null}
    </div>
  );
}

/** Persistent toolbar plus either the camera grid or one focused camera. */
export function ExperienceStage(props: Props) {
  const stageRef = useRef<HTMLDivElement>(null);
  const { token } = useAuth();
  const chrome = useExperienceChrome();
  const [fullscreen, setFullscreen] = useState(false);
  const [frozenUrl, setFrozenUrl] = useState<string | null>(null);
  const [freezeToken, setFreezeToken] = useState(0);

  useEffect(() => {
    const onChange = () => setFullscreen(document.fullscreenElement === stageRef.current);
    document.addEventListener("fullscreenchange", onChange);
    return () => document.removeEventListener("fullscreenchange", onChange);
  }, []);

  useEffect(() => {
    if (!props.editing) {
      setFrozenUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev);
        return null;
      });
      return;
    }
    if (!token || !props.selectedId) return;
    let dead = false;
    void api.cameras
      .liveFrameBlob(token, props.selectedId, false)
      .then((blob) => {
        if (dead) return;
        const next = URL.createObjectURL(blob);
        setFrozenUrl((prev) => {
          if (prev) URL.revokeObjectURL(prev);
          return next;
        });
      })
      .catch(() => undefined);
    return () => {
      dead = true;
    };
  }, [props.editing, freezeToken, token, props.selectedId]);
  const camera = props.cameras.find((item) => item.id === props.selectedId) ?? null;
  const focus = props.mode === "focus" && camera != null;
  const status = camera ? playerLabel(camera, props.liveStatus, props.frameUrl, props.availability[camera.id]) : null;
  const zones = camera ? props.geom[camera.id]?.zones ?? [] : [];
  const lines = camera ? props.geom[camera.id]?.lines ?? [] : [];
  const slots = layoutCellCount(props.layout);
  const pageCameras = props.cameras.slice(props.page * slots, props.page * slots + slots);
  const emptySlots = Math.max(0, slots - pageCameras.length);
  const connected = props.cameras.filter((item) => item.enabled !== false);
  const streamIssues = connected.filter((item) => {
    const row = props.availability[item.id];
    return Boolean(row) && !rowIsFresh(row);
  });
  const analysisIssues = connected.filter((item) => {
    const row = props.availability[item.id];
    if (!row) return false;
    return row.probe === "failed" || (row.connection === "online" && !row.running);
  });
  const analysisDown = chrome?.aiRuntime === "inactive" || analysisIssues.length > 0;
  const analysisCameras = chrome?.aiRuntime === "inactive" ? connected.filter((item) => !rowIsFresh(props.availability[item.id])) : analysisIssues;

  return (
    <section className="flex h-full min-h-0 min-w-0 flex-col" data-testid="video-wall">
      {focus && camera ? (
        <div className="flex h-12 shrink-0 items-center gap-2" data-testid="camera-toolbar" dir="rtl">
          <button
            type="button"
            data-testid="back-to-cameras"
            onClick={props.onBack}
            className="inline-flex shrink-0 items-center gap-1 rounded-[10px] px-2 py-1 text-[13px] text-accent hover:bg-white/5"
          >
            <ArrowRight className="h-4 w-4" aria-hidden />
            {t("x2BackAll")}
          </button>
          <p className="min-w-0 truncate text-[15px] font-medium text-ink" data-testid="workspace-title">
            {camera.name}
          </p>
          <span
            className={`inline-flex items-center gap-1.5 rounded-[8px] border border-[#303637] bg-[#101213] px-2.5 py-1 text-[12px] ${status?.live ? "text-[#58C5A6]" : "text-ink-faint"}`}
            data-testid="focus-live-status"
          >
            <span className="h-1.5 w-1.5 rounded-full" style={{ background: status?.live ? "#4CAF75" : "#666B70" }} aria-hidden />
            {status?.label}
          </span>
          <span className="inline-flex items-center gap-1.5 rounded-[8px] border border-[#303637] bg-[#101213] px-2.5 py-1 text-[12px] text-ink-faint" data-testid="focus-ai-status">
            <span className="h-1.5 w-1.5 rounded-full" style={{ background: props.liveStatus?.running ? "#4CAF75" : "#EAA044" }} aria-hidden />
            {props.liveStatus?.running ? "ניתוח פעיל" : "ניתוח לא פעיל"}
          </span>
          <div className="ms-auto flex items-center gap-1">
            <button type="button" data-testid="focus-detections" aria-pressed={props.detectionsOn} onClick={props.onToggleDetections} className={`inline-flex items-center gap-1 rounded-[8px] px-2 py-1 text-[12px] ${props.detectionsOn ? "bg-[#1C2021] text-[#58C5A6]" : "text-ink-faint"}`}>
              <Scan className="h-3.5 w-3.5" aria-hidden />
              זיהויים
            </button>
            <button type="button" data-testid="focus-geometry" aria-pressed={props.spatialOn} onClick={props.onToggleSpatial} className={`inline-flex items-center gap-1 rounded-[8px] px-2 py-1 text-[12px] ${props.spatialOn ? "bg-[#1C2021] text-[#58C5A6]" : "text-ink-faint"}`}>
              <Layers className="h-3.5 w-3.5" aria-hidden />
              שכבות
            </button>
            <button
              type="button"
              data-testid="focus-fullscreen"
              onClick={() => {
                if (document.fullscreenElement) void document.exitFullscreen();
                else void stageRef.current?.requestFullscreen();
              }}
              className="rounded-[8px] p-1.5 text-ink-faint hover:text-ink"
            >
              {fullscreen ? <Minimize2 className="h-4 w-4" aria-hidden /> : <Maximize2 className="h-4 w-4" aria-hidden />}
            </button>
          </div>
        </div>
      ) : null}
      {!focus ? (
      <div className="flex h-12 shrink-0 items-center gap-3" data-testid="camera-toolbar" dir="rtl">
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
        <div className="flex shrink-0 items-center gap-2">
          {focus ? (
            <p className="text-[15px] font-medium text-ink" data-testid="workspace-title">
              {camera.name}
            </p>
          ) : null}
          <ExperienceClock />
        </div>
        <div className="flex shrink-0 items-center rounded-[8px] border border-[#303637] bg-[#101213] p-1" role="group" data-testid="camera-health" dir="rtl">
          <span className="inline-flex items-center gap-1.5 px-2.5 py-1.5 text-[12px] text-ink-faint" data-testid="experience-camera-count">
            {t("x2TotalCameras")}
            <span className="tabular-nums text-ink" dir="ltr">
              {connected.length}
            </span>
          </span>
          <StatusMenu
            label={t("x2Broadcast")}
            ok={streamIssues.length === 0}
            cameras={streamIssues}
            empty={t("x2BroadcastOk")}
            testId="broadcast-status"
            onOpen={props.onOpen}
          />
          <StatusMenu
            label={t("x2LiveAnalysis")}
            ok={!analysisDown}
            cameras={analysisCameras}
            empty={t("x2AnalysisOk")}
            testId="analysis-status"
            onOpen={props.onOpen}
          />
        </div>
        <div className="flex shrink-0 items-center rounded-[8px] border border-[#303637] bg-[#101213] p-1" role="group" aria-label={t("x2AllCameras")}>
          {LAYOUTS.map((option) => {
            const active = props.layout === option.id;
            return (
              <button
                key={option.id}
                type="button"
                data-testid={`wall-layout-${option.id}`}
                aria-pressed={active}
                onClick={() => props.onLayout(option.id)}
                className={`inline-flex items-center rounded-[6px] px-2.5 py-1.5 text-[12px] text-ink-faint ${
                  active ? "bg-[#1C2021]" : "hover:bg-[#1C2021]/60"
                }`}
              >
                {option.label}
              </button>
            );
          })}
        </div>
        {props.pageCount > 1 && !focus ? (
          <span className="inline-flex items-center gap-0.5 text-[12px] text-ink-muted">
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
      </div>
      ) : null}

      <div
        key={focus ? "focus" : "overview"}
        ref={stageRef}
        className="x2-mode relative min-h-0 flex-1 overflow-hidden rounded-[12px] bg-[#101213]"
        dir="ltr"
      >
        {focus && camera ? (
          <>
            {props.editing && frozenUrl ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img src={frozenUrl} alt="" className="absolute inset-0 h-full w-full object-contain" data-testid="frozen-frame" />
            ) : props.frameUrl ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img key={camera.id} src={props.frameUrl} alt="" className="absolute inset-0 h-full w-full object-contain" />
            ) : (
              <div className="absolute inset-0 flex items-center justify-center px-6 text-center text-[13px] text-ink-faint">
                {status?.label ?? t("x2NoVideo")}
              </div>
            )}
            {props.editing ? (
              <>
                <div ref={props.onGeometryHost} className="absolute inset-0 z-20" data-testid="geometry-host" />
                <div className="absolute start-3 top-3 z-30 flex items-center gap-2 rounded-[8px] bg-[#0B0D0E]/80 px-2.5 py-1 text-[12px] text-ink" data-testid="frozen-label">
                  פריים קפוא לעריכה
                  <button type="button" className="text-[#58C5A6]" onClick={() => setFreezeToken((value) => value + 1)}>
                    רענון
                  </button>
                </div>
              </>
            ) : null}
            {props.spatialOn && props.frameUrl && !props.editing ? (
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
