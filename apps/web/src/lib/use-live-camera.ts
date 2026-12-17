"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { LIVE_FRAME_POLL_MS, LIVE_STATUS_POLL_MS } from "@/lib/live-camera";
import type { LiveStatus } from "@/lib/types";
import { useAuth } from "@/providers/AuthProvider";

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));

/**
 * Live preview + status for an RTSP camera.
 *
 * - Frames are fetched as authenticated blobs (Bearer header), one request at a time, so a slow
 *   network can never queue requests. Polling pauses while the tab is hidden.
 * - Everything is cancelled on unmount / camera change; object URLs are revoked.
 * - The preview is cosmetic: analysis runs on the server whether or not this hook is mounted.
 */
export function useLiveCamera(
  cameraId: string | null | undefined,
  overlay: boolean,
  framePollMs: number = LIVE_FRAME_POLL_MS,
) {
  const { token } = useAuth();
  const [status, setStatus] = useState<LiveStatus | null>(null);
  const [frameUrl, setFrameUrl] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  // status polling
  useEffect(() => {
    setStatus(null);
    if (!token || !cameraId) return;
    let stop = false;
    (async () => {
      while (!stop) {
        try {
          const s = await api.cameras.liveStatus(token, cameraId);
          if (!stop) setStatus(s);
        } catch {
          /* keep the last known status */
        }
        await sleep(LIVE_STATUS_POLL_MS);
      }
    })();
    return () => {
      stop = true;
    };
  }, [token, cameraId, version]);

  // frame polling (only while analysis is enabled on the server)
  const analysisOn = status?.enabled ?? false;
  useEffect(() => {
    if (!token || !cameraId || !analysisOn) {
      setFrameUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev);
        return null;
      });
      return;
    }
    let stop = false;
    const ctrl = new AbortController();
    (async () => {
      while (!stop) {
        if (typeof document !== "undefined" && document.hidden) {
          await sleep(500);
          continue;
        }
        const t0 = performance.now();
        try {
          const blob = await api.cameras.liveFrameBlob(token, cameraId, overlay, ctrl.signal);
          if (stop) return;
          const url = URL.createObjectURL(blob);
          setFrameUrl((prev) => {
            if (prev) URL.revokeObjectURL(prev);
            return url;
          });
        } catch {
          if (stop) return;
          await sleep(1000); // no frame yet / connection down: back off, never hammer the API
          continue;
        }
        await sleep(Math.max(0, framePollMs - (performance.now() - t0)));
      }
    })();
    return () => {
      stop = true;
      ctrl.abort();
      setFrameUrl((prev) => {
        if (prev) URL.revokeObjectURL(prev);
        return null;
      });
    };
  }, [token, cameraId, analysisOn, overlay, framePollMs]);

  return { status, frameUrl, refreshStatus: () => setVersion((v) => v + 1) };
}
