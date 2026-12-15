"use client";

import { Eye, EyeOff, Play, Square } from "lucide-react";
import { useState } from "react";
import { Button } from "@/components/ui/Button";
import { t } from "@/i18n/he";
import { api } from "@/lib/api";
import { formatFps, formatFrameAge, liveStateLabelKey } from "@/lib/live-camera";
import type { LiveStatus } from "@/lib/types";
import { useAuth } from "@/providers/AuthProvider";

type Props = {
  cameraId: string;
  status: LiveStatus | null;
  overlay: boolean;
  onToggleOverlay: () => void;
  spatialDiag?: boolean;
  onToggleSpatialDiag?: () => void;
  /** Called after start/stop so the parent refreshes status + camera list. */
  onChanged: () => void;
};

/** Live RTSP controls + measured stats (received FPS, detection FPS, frame age) for the camera screen. */
export function LiveCameraBar({
  cameraId,
  status,
  overlay,
  onToggleOverlay,
  spatialDiag = false,
  onToggleSpatialDiag,
  onChanged,
}: Props) {
  const { token } = useAuth();
  const [busy, setBusy] = useState(false);
  const running = Boolean(status?.running);
  const analysisEnabled = Boolean(status?.enabled);

  async function toggle() {
    if (!token) return;
    setBusy(true);
    try {
      if (analysisEnabled) await api.cameras.liveStop(token, cameraId);
      else await api.cameras.liveStart(token, cameraId);
    } finally {
      setBusy(false);
      onChanged();
    }
  }

  return (
    <div
      className="flex flex-wrap items-center justify-between gap-2 border-t border-border bg-canvas/80 px-3 py-2"
      dir="rtl"
      data-testid="live-camera-bar"
      data-live-state={status?.connection_state ?? "unknown"}
    >
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-ink-muted">
        <span className="font-medium text-ink" data-testid="live-state">
          {t(liveStateLabelKey(status?.connection_state))}
        </span>
        <span data-testid="live-received-fps">
          {t("liveReceivedFps")}: <bdi dir="ltr">{formatFps(status?.received_fps)}</bdi>
        </span>
        <span data-testid="live-detection-fps">
          {t("liveDetectionFps")}: <bdi dir="ltr">{formatFps(status?.detection_fps_actual)}</bdi>
        </span>
        <span data-testid="live-frame-age">
          {t("liveFrameAge")}: <bdi dir="ltr">{formatFrameAge(status?.frame_age_sec)}</bdi>
        </span>
        {status?.last_error && status.connection_state !== "online" ? (
          <span className="text-ink" data-testid="live-error">
            {status.last_error.message_he}
          </span>
        ) : null}
      </div>
      <div className="flex items-center gap-2">
        <Button
          size="sm"
          variant="ghost"
          onClick={onToggleOverlay}
          aria-pressed={overlay}
          data-testid="live-overlay-toggle"
        >
          {overlay ? <Eye className="h-4 w-4" aria-hidden /> : <EyeOff className="h-4 w-4" aria-hidden />}
          {t("liveOverlayToggle")}
        </Button>
        {onToggleSpatialDiag ? (
          <Button
            size="sm"
            variant="ghost"
            onClick={onToggleSpatialDiag}
            aria-pressed={spatialDiag}
            data-testid="live-spatial-diag-toggle"
            title={t("liveSpatialDiagToggle")}
          >
            {t("liveSpatialDiagToggle")}
          </Button>
        ) : null}
        <Button
          size="sm"
          variant="secondary"
          onClick={() => void toggle()}
          disabled={busy || !status}
          data-testid="live-toggle-analysis"
          data-running={running ? "1" : "0"}
        >
          {analysisEnabled ? <Square className="h-4 w-4" aria-hidden /> : <Play className="h-4 w-4" aria-hidden />}
          {analysisEnabled ? t("liveStopAnalysis") : t("liveStartAnalysis")}
        </Button>
      </div>
    </div>
  );
}
