"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { isFreshLive } from "@/lib/live-intelligence";
import type { Camera } from "@/lib/types";
import { isVirtualCamera } from "@/providers/CatalogProvider";

export type AiRuntime = "active" | "inactive" | "unknown";

export type AiRuntimeReport = {
  runtime: AiRuntime;
  /** Enabled cameras with a fresh analyzed frame. Null until at least one probe returns. */
  available: number | null;
  /** Enabled, non-virtual cameras. */
  enabled: number;
};

/**
 * Measured analysis runtime from existing live-status probes.
 * Disabled and virtual cameras are ignored. Failures stay "unknown" — never a fabricated OK.
 */
export function useAiRuntime(token: string | null, cameras: Camera[]): AiRuntimeReport {
  const [report, setReport] = useState<AiRuntimeReport>({
    runtime: "unknown",
    available: null,
    enabled: 0,
  });
  const enabledKey = cameras
    .filter((camera) => camera.enabled && !isVirtualCamera(camera))
    .map((camera) => camera.id)
    .sort()
    .join(",");

  useEffect(() => {
    if (!token || !enabledKey) {
      setReport({ runtime: "unknown", available: null, enabled: enabledKey ? enabledKey.split(",").length : 0 });
      return;
    }
    const ids = enabledKey.split(",");
    let cancelled = false;
    const probe = async () => {
      const results = await Promise.all(
        ids.map((id) => api.cameras.liveStatus(token, id).catch(() => null)),
      );
      if (cancelled) return;
      const measured = results.filter((status) => status != null);
      if (measured.length === 0) {
        setReport({ runtime: "unknown", available: null, enabled: ids.length });
        return;
      }
      const active = measured.some((status) => status.running === true);
      setReport({
        runtime: active ? "active" : "inactive",
        available: measured.filter((status) => isFreshLive(status, true)).length,
        enabled: ids.length,
      });
    };
    void probe();
    const timer = window.setInterval(() => void probe(), 20_000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [token, enabledKey]);

  return report;
}
