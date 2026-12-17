"use client";

import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/providers/AuthProvider";

const SAMPLE_MS = 4000;

/**
 * One still for the ambient background.
 * Copies the current live JPEG at a fixed interval, or the stored snapshot.
 * Never blurs every decoded frame and never opens a second decoder.
 */
export function useAmbientStill(cameraId: string | null, liveFrameUrl: string | null): string | null {
  const { token } = useAuth();
  const [url, setUrl] = useState<string | null>(null);
  const liveRef = useRef(liveFrameUrl);
  const tokenRef = useRef(token);
  liveRef.current = liveFrameUrl;
  tokenRef.current = token;

  useEffect(() => {
    if (!cameraId) {
      setUrl(null);
      return;
    }
    let current: string | null = null;
    let stop = false;

    const publish = (next: string) => {
      if (current && current !== next) URL.revokeObjectURL(current);
      current = next;
      setUrl(next);
    };

    const sample = async () => {
      const live = liveRef.current;
      if (live) {
        try {
          const res = await fetch(live);
          const blob = await res.blob();
          if (!stop && blob.size > 32) {
            publish(URL.createObjectURL(blob));
            return;
          }
        } catch {
          /* stored snapshot below */
        }
      }
      const auth = tokenRef.current;
      if (!auth) return;
      try {
        const blob = await api.cameras.snapshotBlob(auth, cameraId);
        if (!stop && blob.size > 32) publish(URL.createObjectURL(blob));
      } catch {
        /* keep the previous still; the shell stays obsidian when there is none */
      }
    };

    void sample();
    const id = window.setInterval(() => void sample(), SAMPLE_MS);
    return () => {
      stop = true;
      window.clearInterval(id);
      if (current) URL.revokeObjectURL(current);
    };
  }, [cameraId]);

  return url;
}
