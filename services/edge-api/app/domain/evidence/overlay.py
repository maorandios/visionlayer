"""Draw evidence on the analyzed frame. Never reuse a box from another frame."""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np


def _px(point: Any, width: int, height: int) -> tuple[int, int] | None:
    if not isinstance(point, (list, tuple)) or len(point) < 2:
        return None
    x, y = float(point[0]), float(point[1])
    if 0.0 <= x <= 1.5 and 0.0 <= y <= 1.5:
        return int(round(x * width)), int(round(y * height))
    return int(round(x)), int(round(y))


def render_evidence_snapshot(frame: np.ndarray, context: dict[str, Any]) -> np.ndarray:
    out = frame.copy()
    height, width = out.shape[:2]
    points = context.get("geometry_points") or []
    pixels = [p for p in (_px(pt, width, height) for pt in points) if p is not None]
    if len(pixels) >= 3:
        cv2.polylines(out, [np.array(pixels, dtype=np.int32)], True, (88, 197, 166), 2)
    elif len(pixels) == 2:
        cv2.line(out, pixels[0], pixels[1], (88, 197, 166), 2)
        direction = str(context.get("direction") or "")
        if direction:
            cv2.arrowedLine(out, pixels[0], pixels[1], (0, 200, 255), 2, tipLength=0.08)

    bbox = context.get("bbox")
    if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
        x1, y1, x2, y2 = (int(v) for v in bbox)
        cv2.rectangle(out, (x1, y1), (x2, y2), (0, 200, 255), 2)
        label = str(context.get("object_class") or "")
        track = context.get("track_id")
        if track is not None:
            label = f"{label} #{track}".strip()
        if label:
            cv2.putText(out, label, (x1, max(16, y1 - 6)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 200, 255), 1, cv2.LINE_AA)

    ref = context.get("reference_point") or context.get("intersection_point")
    pix = _px(ref, width, height)
    if pix is not None:
        cv2.circle(out, pix, 5, (0, 220, 255), -1)
    return out
