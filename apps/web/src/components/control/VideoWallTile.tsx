"use client";

import { Camera as CameraIcon } from "lucide-react";
import { useSnapshotUrl } from "@/components/rules/wizard/CameraSnapshot";
import { t } from "@/i18n/he";
import {
  cameraUiStatusDotClass,
  cameraUiStatusLabelHe,
  resolveCameraUiStatus,
} from "@/lib/camera-status";
import type { Camera } from "@/lib/types";

type Props = {
  camera: Camera;
  selected?: boolean;
  hasCritical?: boolean;
  onSelect: () => void;
  onEnlarge: () => void;
};

/**
 * Compact video-wall cell — snapshot preview (no duplicate live decode per tile).
 * Aspect preserved via object-contain; enlarge opens full CameraStage.
 */
export function VideoWallTile({ camera, selected, hasCritical, onSelect, onEnlarge }: Props) {
  const url = useSnapshotUrl(camera.id);
  const ui = resolveCameraUiStatus({
    enabled: camera.enabled,
    status: camera.status,
    hasVideo: Boolean(url),
  });
  const unavailable = ui === "offline" || ui === "source_error" || ui === "disabled" || !url;

  return (
    <button
      type="button"
      data-testid="video-wall-tile"
      data-camera-id={camera.id}
      data-selected={selected ? "true" : "false"}
      aria-pressed={selected}
      onClick={onSelect}
      onDoubleClick={(e) => {
        e.preventDefault();
        onEnlarge();
      }}
      className={`group relative flex min-h-0 min-w-0 flex-col overflow-hidden border bg-canvas text-start transition ${
        selected ? "border-accent" : hasCritical ? "border-danger/70" : "border-border"
      }`}
    >
      <div className="relative min-h-0 flex-1 bg-black" dir="ltr">
        {url && !unavailable ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={url} alt="" className="absolute inset-0 h-full w-full object-contain" />
        ) : (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-1 text-ink-faint">
            <CameraIcon className="h-6 w-6" strokeWidth={1.5} aria-hidden />
            <span className="px-2 text-center text-[12px]">
              {ui === "disabled" ? cameraUiStatusLabelHe(ui) : t("cameraVideoUnavailable")}
            </span>
          </div>
        )}
        {hasCritical ? (
          <span
            className="absolute start-1 top-1 h-2 w-2 rounded-full bg-danger"
            title={t("statusStripNewCritical")}
            aria-label={t("statusStripNewCritical")}
          />
        ) : null}
      </div>
      <div className="flex shrink-0 items-center justify-between gap-1.5 border-t border-border bg-toolbar px-2 py-1">
        <span className="truncate text-[13px] font-medium text-ink">{camera.name}</span>
        <span className="inline-flex shrink-0 items-center gap-1.5 text-[12px] text-ink-muted">
          <span className={`h-1.5 w-1.5 rounded-full ${cameraUiStatusDotClass(ui)}`} aria-hidden />
          {cameraUiStatusLabelHe(ui)}
        </span>
      </div>
    </button>
  );
}
