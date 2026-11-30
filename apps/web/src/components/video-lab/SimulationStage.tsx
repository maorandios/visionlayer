"use client";

import { useCallback, useEffect, useRef } from "react";
import type { Line, SimulationOverlayFrame, Zone } from "@/lib/types";

type Props = {
  videoUrl: string | null;
  zones: Zone[];
  lines: Line[];
  overlays: SimulationOverlayFrame[];
  /** Backend simulation clock (source seconds) — used to start in sync. */
  simTimeSec: number | null;
  playing: boolean;
  behindRealtime?: boolean;
  onVideoTime?: (sec: number) => void;
  drawMode?: "none" | "zone" | "line";
  draftPoints?: number[][];
  onDraftPoint?: (norm: [number, number]) => void;
};

/**
 * Smooth HTML5 playback. We snap once when simulation becomes ready, then let
 * the video play freely. Overlays follow video.currentTime. Constant seeking /
 * pause-to-sync is what caused the laggy feel.
 */
export function SimulationStage({
  videoUrl,
  zones,
  lines,
  overlays,
  simTimeSec,
  playing,
  behindRealtime,
  onVideoTime,
  drawMode = "none",
  draftPoints = [],
  onDraftPoint,
}: Props) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const startedRef = useRef(false);
  const overlaysRef = useRef(overlays);
  const zonesRef = useRef(zones);
  const linesRef = useRef(lines);
  const draftRef = useRef(draftPoints);
  overlaysRef.current = overlays;
  zonesRef.current = zones;
  linesRef.current = lines;
  draftRef.current = draftPoints;

  const drawFrame = useCallback(() => {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas) return;
    const w = video.clientWidth;
    const h = video.clientHeight;
    if (w < 2 || h < 2) return;
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, w, h);

    const t = video.currentTime;

    for (const z of zonesRef.current.filter((x) => x.enabled)) {
      const pts = z.points || [];
      if (pts.length < 3) continue;
      ctx.beginPath();
      pts.forEach((p: number[], i: number) => {
        const x = p[0] * w;
        const y = p[1] * h;
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.closePath();
      ctx.fillStyle = "rgba(37, 99, 235, 0.12)";
      ctx.fill();
      ctx.strokeStyle = "rgba(37, 99, 235, 0.85)";
      ctx.lineWidth = 2;
      ctx.stroke();
    }

    for (const ln of linesRef.current.filter((x) => x.enabled)) {
      const pts = ln.points || [];
      if (pts.length < 2) continue;
      ctx.beginPath();
      ctx.moveTo(pts[0][0] * w, pts[0][1] * h);
      ctx.lineTo(pts[1][0] * w, pts[1][1] * h);
      ctx.strokeStyle = "rgba(220, 38, 38, 0.9)";
      ctx.lineWidth = 2;
      ctx.stroke();
    }

    const draft = draftRef.current;
    if (draft.length) {
      ctx.beginPath();
      draft.forEach((p, i) => {
        const x = p[0] * w;
        const y = p[1] * h;
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
        ctx.fillStyle = "#f59e0b";
        ctx.fillRect(x - 3, y - 3, 6, 6);
      });
      ctx.strokeStyle = "#f59e0b";
      ctx.lineWidth = 2;
      ctx.stroke();
    }

    let best: SimulationOverlayFrame | null = null;
    let bestDt = Infinity;
    for (const o of overlaysRef.current) {
      const dt = Math.abs(Number(o.timestamp_sec) - t);
      if (dt < bestDt) {
        bestDt = dt;
        best = o;
      }
    }
    if (best && bestDt < 0.85) {
      const vw = video.videoWidth || 1;
      const vh = video.videoHeight || 1;
      const sx = w / vw;
      const sy = h / vh;
      for (const box of best.boxes || []) {
        const b = box.bbox;
        if (!b || b.length < 4) continue;
        const x1 = b[0] * sx;
        const y1 = b[1] * sy;
        const x2 = b[2] * sx;
        const y2 = b[3] * sy;
        ctx.strokeStyle = "#22c55e";
        ctx.lineWidth = 2;
        ctx.strokeRect(x1, y1, x2 - x1, y2 - y1);
        const ax = (x1 + x2) / 2;
        const ay = y2;
        ctx.fillStyle = "#22c55e";
        ctx.beginPath();
        ctx.arc(ax, ay, 3, 0, Math.PI * 2);
        ctx.fill();
        const label = `${box.class ?? "?"} #${box.track_id ?? "?"} ${(Number(box.confidence ?? 0) * 100).toFixed(0)}%`;
        ctx.font = "12px Google Sans, sans-serif";
        ctx.fillStyle = "rgba(0,0,0,0.65)";
        ctx.fillRect(x1, Math.max(0, y1 - 16), ctx.measureText(label).width + 6, 16);
        ctx.fillStyle = "#fff";
        ctx.fillText(label, x1 + 3, Math.max(12, y1 - 4));
      }
    }

    const m = Math.floor(t / 60);
    const s = (t % 60).toFixed(1);
    const clock = `${String(m).padStart(2, "0")}:${s.padStart(4, "0")}`;
    ctx.fillStyle = "rgba(0,0,0,0.55)";
    ctx.fillRect(8, h - 28, 88, 20);
    ctx.fillStyle = "#fff";
    ctx.font = "12px monospace";
    ctx.fillText(clock, 14, h - 13);
  }, []);

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;

    if (!playing) {
      video.pause();
      startedRef.current = false;
      return;
    }

    if (!startedRef.current) {
      if (simTimeSec != null) {
        try {
          video.currentTime = Math.max(0, simTimeSec);
        } catch {
          /* ignore seek abort */
        }
      }
      startedRef.current = true;
    }
    void video.play().catch(() => undefined);
  }, [playing, simTimeSec]);

  useEffect(() => {
    let raf = 0;
    const tick = () => {
      drawFrame();
      raf = window.requestAnimationFrame(tick);
    };
    raf = window.requestAnimationFrame(tick);
    return () => window.cancelAnimationFrame(raf);
  }, [drawFrame, videoUrl]);

  return (
    <div className="relative overflow-hidden rounded-xl border border-border bg-black" dir="ltr">
      {videoUrl ? (
        <>
          <video
            ref={videoRef}
            src={videoUrl}
            className="aspect-video w-full"
            playsInline
            muted
            preload="auto"
            onTimeUpdate={() => {
              const v = videoRef.current;
              if (v && onVideoTime && !playing) onVideoTime(v.currentTime);
            }}
          />
          <canvas
            ref={canvasRef}
            className={`pointer-events-none absolute inset-0 h-full w-full ${
              drawMode !== "none" ? "pointer-events-auto cursor-crosshair" : ""
            }`}
            onClick={(e) => {
              if (drawMode === "none" || !onDraftPoint) return;
              const canvas = canvasRef.current;
              if (!canvas) return;
              const rect = canvas.getBoundingClientRect();
              const x = (e.clientX - rect.left) / rect.width;
              const y = (e.clientY - rect.top) / rect.height;
              onDraftPoint([
                Math.min(1, Math.max(0, x)),
                Math.min(1, Math.max(0, y)),
              ]);
            }}
          />
        </>
      ) : (
        <div className="flex aspect-video items-center justify-center bg-muted text-sm text-ink-muted">
          בחרו או העלו סרטון
        </div>
      )}
      {behindRealtime ? (
        <div className="absolute left-2 top-2 rounded bg-amber-600/90 px-2 py-1 text-[11px] text-white">
          העיבוד איטי מזמן־אמת
        </div>
      ) : null}
    </div>
  );
}
