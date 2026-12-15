"use client";

import { Camera as CameraIcon } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";
import { LiveCameraBar } from "@/components/operations/LiveCameraBar";
import { useSnapshotUrl } from "@/components/rules/wizard/CameraSnapshot";
import { Button } from "@/components/ui/Button";
import { t } from "@/i18n/he";
import { api } from "@/lib/api";
import { cameraCapabilities } from "@/lib/camera-capabilities";
import { liveStateToCameraStatus } from "@/lib/live-camera";
import { computeArrowLayouts, toPixels } from "@/lib/line-direction";
import { useLiveCamera } from "@/lib/use-live-camera";
import {
  cameraUiStatusLabelHe,
  resolveCameraUiStatus,
  type CameraUiStatus,
} from "@/lib/camera-status";
import { pointsToSvgPath, type Point } from "@/lib/polygon";
import type { Camera, Line, Zone } from "@/lib/types";
import { useAuth } from "@/providers/AuthProvider";
import { isVirtualCamera } from "@/providers/CatalogProvider";

/** Native camera frame aspect used across VisionLayer (16:9). */
const W = 640;
const H = 360;

type SpatialDiag = {
  frame_seq?: number;
  tracks?: Array<Record<string, unknown>>;
  rejections?: Array<Record<string, unknown>>;
  confirmed_crossings?: Array<Record<string, unknown>>;
  zones?: Array<{ id: string; name: string; points: number[][] }>;
  lines?: Array<{ id: string; name: string; points: number[][] }>;
};

type Props = {
  camera: Camera;
  zones?: Zone[];
  lines?: Line[];
  /** When true, draw all zones/lines overlays (zones tab). */
  showOverlays?: boolean;
  selectedZoneId?: string | null;
  selectedLineId?: string | null;
  aiAvailable?: boolean;
  onRetrySnapshot?: () => void;
  /** Live cameras: called after start/stop analysis so the camera list can refresh. */
  onLiveChanged?: () => void;
};

/**
 * Camera stage — shows the full broadcast frame (contain / letterbox),
 * never cropped. Offline / source-error replace broken media with a clear state.
 */
export function CameraStage({
  camera,
  zones = [],
  lines = [],
  showOverlays = false,
  selectedZoneId,
  selectedLineId,
  aiAvailable = true,
  onRetrySnapshot,
  onLiveChanged,
}: Props) {
  const { token } = useAuth();
  const snapshotUrl = useSnapshotUrl(camera.id);
  const virtual = isVirtualCamera(camera);
  const isLive = cameraCapabilities(camera).isLive;
  const [overlay, setOverlay] = useState(true);
  const [spatialDiagOn, setSpatialDiagOn] = useState(false);
  const [diag, setDiag] = useState<SpatialDiag | null>(null);
  // Live RTSP cameras: real-time frames from the server's decoder (no browser-side decoding).
  const { status: live, frameUrl, refreshStatus } = useLiveCamera(isLive ? camera.id : null, overlay);
  const url = isLive ? (frameUrl ?? snapshotUrl) : snapshotUrl;
  const ui = resolveCameraUiStatus({
    enabled: isLive && live ? live.enabled : camera.enabled,
    status: isLive && live ? liveStateToCameraStatus(live.connection_state) : camera.status,
    hasVideo: Boolean(url),
    aiAvailable,
  });
  const unavailable = ui === "offline" || ui === "source_error";
  const noVideoYet = !url && !unavailable && ui === "connecting" && !virtual;
  const drawGeom = showOverlays || spatialDiagOn;
  const diagZones = spatialDiagOn && diag?.zones?.length ? diag.zones : zones;
  const diagLines = spatialDiagOn && diag?.lines?.length ? diag.lines : lines;

  useEffect(() => {
    if (!spatialDiagOn || !token || !isLive || !live?.enabled) {
      setDiag(null);
      return;
    }
    let stop = false;
    (async () => {
      while (!stop) {
        try {
          const d = await api.cameras.liveSpatialDiagnostics(token, camera.id);
          if (!stop) setDiag(d);
        } catch {
          /* keep last */
        }
        await new Promise((r) => setTimeout(r, 500));
      }
    })();
    return () => {
      stop = true;
    };
  }, [spatialDiagOn, token, isLive, live?.enabled, camera.id]);

  return (
    <>
    <div
      className="relative flex h-full min-h-0 w-full flex-1 items-center justify-center overflow-hidden bg-canvas max-lg:aspect-video max-lg:h-auto max-lg:flex-none"
      data-testid="ops-camera-stage"
      data-ui-status={ui}
      data-spatial-diag={spatialDiagOn ? "1" : "0"}
      dir="ltr"
    >
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className="h-full max-h-full w-full max-w-full"
        preserveAspectRatio="xMidYMid meet"
        aria-hidden
      >
        <rect width={W} height={H} fill="#101722" />
        {url ? (
          <image href={url} x={0} y={0} width={W} height={H} preserveAspectRatio="none" />
        ) : null}
        {drawGeom && url && !unavailable
          ? diagZones.map((z) => {
              const pts = ("points" in z ? z.points : null) as Point[] | null;
              if (!pts || pts.length < 3) return null;
              const selected = z.id === selectedZoneId;
              return (
                <path
                  key={z.id}
                  d={pointsToSvgPath(pts, W, H)}
                  fill={selected ? "rgba(255,106,43,0.28)" : "rgba(255,106,43,0.12)"}
                  stroke="var(--color-accent)"
                  strokeWidth={selected ? 3 : 2}
                />
              );
            })
          : null}
        {drawGeom && url && !unavailable
          ? diagLines.map((ln) => {
              const pts = ln.points as Point[] | undefined;
              const a = pts?.[0];
              const b = pts?.[1];
              if (!a || !b) return null;
              const selected = ln.id === selectedLineId;
              const px = toPixels(a, b, W, H);
              const arrows = spatialDiagOn ? computeArrowLayouts(px.a, px.b, 36, 14) : [];
              return (
                <g key={ln.id}>
                  <line
                    x1={a[0] * W}
                    y1={a[1] * H}
                    x2={b[0] * W}
                    y2={b[1] * H}
                    stroke="#dc2626"
                    strokeWidth={selected ? 4 : 3}
                    strokeLinecap="round"
                  />
                  <circle cx={a[0] * W} cy={a[1] * H} r={5} fill="#fff" stroke="#dc2626" strokeWidth={2} />
                  <circle cx={b[0] * W} cy={b[1] * H} r={5} fill="#fff" stroke="#dc2626" strokeWidth={2} />
                  {arrows.map((ar) => (
                    <g key={ar.side}>
                      <line
                        x1={ar.base.x}
                        y1={ar.base.y}
                        x2={ar.tip.x}
                        y2={ar.tip.y}
                        stroke="#dc2626"
                        strokeWidth={2}
                      />
                      <circle cx={ar.tip.x} cy={ar.tip.y} r={3} fill="#dc2626" />
                    </g>
                  ))}
                </g>
              );
            })
          : null}
        {spatialDiagOn && diag?.tracks
          ? diag.tracks.map((tr, i) => {
              const tid = String(tr.track_id ?? i);
              const stab = (tr.stabilized_point as number[] | undefined) || null;
              const raw = (tr.raw_point as number[] | undefined) || null;
              const traj = (tr.trajectory as number[][] | undefined) || [];
              const label = `${tid} ${String(tr.object_family || "")} ${String(tr.class || "")}`.trim();
              return (
                <g key={`tr-${tid}`}>
                  {traj.length > 1 ? (
                    <polyline
                      points={traj.map((p) => `${p[0] * W},${p[1] * H}`).join(" ")}
                      fill="none"
                      stroke="rgba(56,189,248,0.9)"
                      strokeWidth={2}
                    />
                  ) : null}
                  {raw ? (
                    <circle cx={raw[0] * W} cy={raw[1] * H} r={3} fill="rgba(251,191,36,0.9)" />
                  ) : null}
                  {stab ? (
                    <>
                      <circle cx={stab[0] * W} cy={stab[1] * H} r={4} fill="#22c55e" />
                      <text
                        x={stab[0] * W + 6}
                        y={stab[1] * H - 6}
                        fill="#e2e8f0"
                        fontSize={10}
                        style={{ paintOrder: "stroke", stroke: "#0f172a", strokeWidth: 3 }}
                      >
                        {label}
                      </text>
                    </>
                  ) : null}
                </g>
              );
            })
          : null}
        {spatialDiagOn && diag?.confirmed_crossings
          ? diag.confirmed_crossings.map((c, i) => {
              const p = (c.intersection as number[] | undefined) || (c.point as number[] | undefined);
              if (!p) return null;
              return (
                <circle
                  key={`cross-${i}`}
                  cx={p[0] * W}
                  cy={p[1] * H}
                  r={6}
                  fill="none"
                  stroke="#a3e635"
                  strokeWidth={2}
                />
              );
            })
          : null}
        {spatialDiagOn && diag?.rejections
          ? diag.rejections.slice(-8).map((r, i) => {
              const p = r.point as number[] | undefined;
              if (!p) return null;
              return (
                <text
                  key={`rej-${i}`}
                  x={p[0] * W}
                  y={p[1] * H}
                  fill="#f87171"
                  fontSize={9}
                  textAnchor="middle"
                >
                  {String(r.reason || "reject")}
                </text>
              );
            })
          : null}
      </svg>

      {unavailable ? (
        <OfflineOverlay camera={camera} ui={ui} onRetry={onRetrySnapshot} />
      ) : noVideoYet || !url ? (
        <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center gap-2 text-ink-faint">
          <CameraIcon className="h-10 w-10" strokeWidth={1.5} aria-hidden />
          <p className="text-sm">{virtual ? t("previewRecorded") : isLive ? t("liveNoFrame") : t("noLiveYet")}</p>
        </div>
      ) : ui === "ai_unavailable" ? (
        <div className="pointer-events-none absolute inset-x-0 top-0 flex justify-center px-3 pt-3">
          <div className="rounded-md border border-warning/30 bg-canvas/80 px-3 py-1.5 text-center text-xs text-ink backdrop-blur-sm">
            <p className="font-medium">{t("cameraAiDownTitle")}</p>
            <p className="text-ink-muted">{t("cameraAiDownHint")}</p>
          </div>
        </div>
      ) : null}

      <div className="pointer-events-none absolute inset-x-0 bottom-0 flex justify-start px-3 py-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="video-chip rounded-sm px-2 py-0.5 text-[11px] font-medium">{camera.name}</span>
          <span className="video-chip rounded-sm px-2 py-0.5 text-[10px] text-ink-muted">
            {virtual ? t("testSourceBadge") : cameraUiStatusLabelHe(ui)}
          </span>
          {spatialDiagOn && diag?.frame_seq != null ? (
            <span className="video-chip rounded-sm px-2 py-0.5 text-[10px] text-ink-muted">
              seq {diag.frame_seq}
            </span>
          ) : null}
        </div>
      </div>
    </div>
    {isLive ? (
      <LiveCameraBar
        cameraId={camera.id}
        status={live}
        overlay={overlay}
        onToggleOverlay={() => setOverlay((v) => !v)}
        spatialDiag={spatialDiagOn}
        onToggleSpatialDiag={() => setSpatialDiagOn((v) => !v)}
        onChanged={() => {
          refreshStatus();
          onLiveChanged?.();
        }}
      />
    ) : null}
    </>
  );
}

function OfflineOverlay({
  camera,
  ui,
  onRetry,
}: {
  camera: Camera;
  ui: CameraUiStatus;
  onRetry?: () => void;
}) {
  return (
    <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-canvas/90 px-4 text-center" data-testid="ops-camera-offline">
      <CameraIcon className="h-10 w-10 text-ink-faint" strokeWidth={1.5} aria-hidden />
      <div className="space-y-1">
        <p className="text-sm font-medium text-ink">{t("cameraFocusOffline")}</p>
        <p className="text-xs text-ink-muted">{camera.name}</p>
        <p className="text-xs text-ink-faint">
          {cameraUiStatusLabelHe(ui)}
          {ui === "source_error" ? ` · ${t("cameraSourceErrorHint")}` : ` · ${t("cameraVideoUnavailableHint")}`}
        </p>
      </div>
      <div className="pointer-events-auto flex flex-wrap justify-center gap-2">
        {onRetry ? (
          <Button size="sm" variant="secondary" onClick={onRetry}>
            {t("retry")}
          </Button>
        ) : null}
        <Link href={`/cameras/${camera.id}/edit`}>
          <Button size="sm" variant="secondary">
            {t("checkCameraSettings")}
          </Button>
        </Link>
      </div>
    </div>
  );
}
