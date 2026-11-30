"use client";

import { useCallback, useEffect, useRef } from "react";
import type { Line, SimulationOverlayFrame, Zone } from "@/lib/types";

type Props = {
  videoUrl: string | null;
  zones: Zone[];
  lines: Line[];
  overlays: SimulationOverlayFrame[];
  /** Authoritative simulation clock (source seconds). When set, video seeks to it. */
  simTimeSec: number | null;
  playing: boolean;
  behindRealtime?: boolean;
  onVideoTime?: (sec: number) => void;
  drawMode?: "none" | "zone" | "line";
  draftPoints?: number[][];
  onDraftPoint?: (norm: [number, number]) => void;
};

/** Video + overlays synchronized to simulation source timestamps. */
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
  const lastSeek = useRef(0);

  const draw = useCallback(() => {
    const video = videoRef.current;
    const canvas = canvasRef.current;
    if (!video || !canvas) return;
    const w = video.clientWidth;
    const h = video.clientHeight;
    if (w < 2 || h < 2) return;
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, w, h);

    const t = simTimeSec ?? video.currentTime;

    // Zones
    for (const z of zones.filter((x) => x.enabled)) {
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

    // Lines
    for (const ln of lines.filter((x) => x.enabled)) {
      const pts = ln.points || [];
      if (pts.length < 2) continue;
      ctx.beginPath();
      ctx.moveTo(pts[0][0] * w, pts[0][1] * h);
      ctx.lineTo(pts[1][0] * w, pts[1][1] * h);
      ctx.strokeStyle = "rgba(220, 38, 38, 0.9)";
      ctx.lineWidth = 2;
      ctx.stroke();
    }

    // Draft drawing
    if (draftPoints.length) {
      ctx.beginPath();
      draftPoints.forEach((p, i) => {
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

    // Nearest overlay by source time
    let best: SimulationOverlayFrame | null = null;
    let bestDt = Infinity;
    for (const o of overlays) {
      const dt = Math.abs(Number(o.timestamp_sec) - t);
      if (dt < bestDt) {
        bestDt = dt;
        best = o;
      }
    }
    if (best && bestDt < 0.6) {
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
        // bottom-center anchor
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

    // Clock
    const m = Math.floor(t / 60);
    const s = (t % 60).toFixed(1);
    const clock = `${String(m).padStart(2, "0")}:${s.padStart(4, "0")}`;
    ctx.fillStyle = "rgba(0,0,0,0.55)";
    ctx.fillRect(8, h - 28, 88, 20);
    ctx.fillStyle = "#fff";
    ctx.font = "12px monospace";
    ctx.fillText(clock, 14, h - 13);
  }, [zones, lines, overlays, simTimeSec, draftPoints]);

  // Sync video element to simulation clock (backend-paced)
  useEffect(() => {
    const video = videoRef.current;
    if (!video || simTimeSec == null) return;
    const drift = Math.abs(video.currentTime - simTimeSec);
    if (drift > 0.35 && Date.now() - lastSeek.current > 200) {
      video.currentTime = Math.max(0, simTimeSec);
      lastSeek.current = Date.now();
    }
    if (playing) {
      void video.play().catch(() => undefined);
    } else {
      video.pause();
    }
  }, [simTimeSec, playing]);

  useEffect(() => {
    const id = window.setInterval(draw, 100);
    return () => window.clearInterval(id);
  }, [draw]);

  useEffect(() => {
    draw();
  }, [draw, videoUrl]);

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
            onTimeUpdate={() => {
              const v = videoRef.current;
              if (v && onVideoTime && simTimeSec == null) onVideoTime(v.currentTime);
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
          העיבוד מאחר אחרי הווידאו — הסימולציה מואטת לסנכרון
        </div>
      ) : null}
    </div>
  );
}
