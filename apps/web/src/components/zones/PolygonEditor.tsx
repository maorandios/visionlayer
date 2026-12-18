"use client";

import { useCallback, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useGeometryHost } from "@/components/experience/geometry-host";
import { Button } from "@/components/ui/Button";
import { clientToViewBoxPoint, pixelToNormalized, pointsToSvgPath, type Point } from "@/lib/polygon";
import { t } from "@/i18n/he";

const W = 640;
const H = 360;

type Props = {
  points: Point[];
  onChange: (points: Point[]) => void;
  backgroundImageUrl?: string | null;
};

export function PolygonEditor({ points, onChange, backgroundImageUrl }: Props) {
  const svgRef = useRef<SVGSVGElement>(null);
  const host = useGeometryHost();
  const [dragIndex, setDragIndex] = useState<number | null>(null);

  const toPoint = useCallback((clientX: number, clientY: number): Point | null => {
    const svg = svgRef.current;
    if (!svg) return null;
    if (host) return clientToViewBoxPoint(svg, clientX, clientY, W, H);
    const rect = svg.getBoundingClientRect();
    return pixelToNormalized(clientX - rect.left, clientY - rect.top, rect.width, rect.height);
  }, [host]);

  const handlePointer = useCallback(
    (clientX: number, clientY: number) => {
      const next = toPoint(clientX, clientY);
      if (!next) return;
      onChange([...points, next]);
    },
    [onChange, points, toPoint],
  );

  const surface = (
      <div
        className={host ? "absolute inset-0" : "relative overflow-hidden rounded-lg border border-border bg-muted"}
        dir="ltr"
      >
        <svg
          ref={svgRef}
          viewBox={`0 0 ${W} ${H}`}
          className={host ? "h-full w-full touch-none" : "aspect-video w-full touch-none bg-canvas"}
          preserveAspectRatio={host ? "xMidYMid meet" : undefined}
          onPointerDown={(e) => {
            if (dragIndex !== null) return;
            handlePointer(e.clientX, e.clientY);
          }}
        >
          {backgroundImageUrl && !host ? (
            <image href={backgroundImageUrl} x={0} y={0} width={W} height={H} preserveAspectRatio="xMidYMid slice" />
          ) : host ? null : (
            <>
              <rect width={W} height={H} fill="url(#grid)" opacity={0.15} />
              <defs>
                <pattern id="grid" width="32" height="32" patternUnits="userSpaceOnUse">
                  <path d="M 32 0 L 0 0 0 32" fill="none" stroke="#737373" strokeWidth="0.5" />
                </pattern>
              </defs>
            </>
          )}
          {points.length >= 2 ? (
            <path
              d={pointsToSvgPath(points, W, H)}
              fill="rgba(23,23,23,0.12)"
              stroke="var(--color-accent)"
              strokeWidth={2}
            />
          ) : null}
          {points.map((p, i) => {
            const x = p[0] * W;
            const y = p[1] * H;
            return (
              <circle
                key={`${p[0]}-${p[1]}-${i}`}
                cx={x}
                cy={y}
                r={8}
                fill="#fff"
                stroke="var(--color-accent)"
                strokeWidth={2}
                onPointerDown={(e) => {
                  e.stopPropagation();
                  setDragIndex(i);
                }}
                onPointerMove={(e) => {
                  if (dragIndex !== i) return;
                  const svg = svgRef.current;
                  if (!svg) return;
                  const nextPoint = host
                    ? clientToViewBoxPoint(svg, e.clientX, e.clientY, W, H)
                    : pixelToNormalized(
                        e.clientX - svg.getBoundingClientRect().left,
                        e.clientY - svg.getBoundingClientRect().top,
                        svg.getBoundingClientRect().width,
                        svg.getBoundingClientRect().height,
                      );
                  const next = [...points];
                  next[i] = nextPoint;
                  onChange(next);
                }}
                onPointerUp={() => setDragIndex(null)}
              />
            );
          })}
        </svg>
        {!backgroundImageUrl && !host ? (
          <p className="absolute bottom-2 start-2 rounded-lg bg-surface/90 px-2 py-1 text-xs text-ink-muted">
            {t("previewPlaceholder")}
          </p>
        ) : null}
      </div>
  );

  return (
    <div className="space-y-3">
      {host ? createPortal(surface, host) : surface}
      <p className="text-xs text-ink-muted">{host ? "הפריים על המסך קפוא. סמנו את האזור ישירות על הווידאו." : t("tapToAddPoint")}</p>
      <div className="flex flex-wrap gap-2">
        <Button
          variant="secondary"
          onClick={() => onChange(points.slice(0, -1))}
          disabled={points.length === 0}
        >
          {t("undoPoint")}
        </Button>
        <Button variant="secondary" onClick={() => onChange([])} disabled={points.length === 0}>
          {t("clearPoints")}
        </Button>
      </div>
    </div>
  );
}
