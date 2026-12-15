/**
 * Live RTSP camera helpers — pure functions (no React) so they stay unit-testable.
 */

import type { HeKey } from "@/i18n/he";
import type { LiveStatus } from "@/lib/types";

export type LiveConnectionState = LiveStatus["connection_state"];

/** Connection state -> Hebrew label key. */
export function liveStateLabelKey(state: LiveConnectionState | undefined): HeKey {
  switch (state) {
    case "online":
      return "liveStateOnline";
    case "connecting":
      return "liveStateConnecting";
    case "reconnecting":
      return "liveStateReconnecting";
    case "offline":
      return "liveStateOffline";
    case "error":
      return "liveStateError";
    default:
      return "liveStateDisabled";
  }
}

/** Live connection state -> the persisted-status vocabulary used by `resolveCameraUiStatus`. */
export function liveStateToCameraStatus(state: LiveConnectionState | undefined): string {
  switch (state) {
    case "online":
      return "online";
    case "connecting":
    case "reconnecting":
      return "connecting";
    case "error":
      return "source_error";
    default:
      return "offline";
  }
}

export function formatFps(v: number | undefined | null): string {
  if (v === undefined || v === null || !Number.isFinite(v)) return "—";
  return v.toFixed(1);
}

export function formatFrameAge(seconds: number | undefined | null): string {
  if (seconds === undefined || seconds === null || !Number.isFinite(seconds)) return "—";
  if (seconds < 1) return `${Math.round(seconds * 1000)}ms`;
  return `${seconds.toFixed(1)}s`;
}

/** Frame polling interval in ms (bounded: the server also caps preview at ~10 FPS). */
export const LIVE_FRAME_POLL_MS = 120;
export const LIVE_STATUS_POLL_MS = 2000;
