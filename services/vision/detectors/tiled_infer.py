"""Tiled inference for small/distant objects (Phase 3.3.3).

Runs YOLOX on original-resolution crops (and optionally the full frame), maps boxes
back to full-frame coordinates, then class-aware NMS. One merged list per frame —
callers keep a single ByteTrack instance.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Sequence

import numpy as np

from detectors.base import RawDetection
from detectors.yolox_onnx import CONFUSED_CLASS_GROUPS, PRIMARY_CLASSES, _iou_xyxy, _nms


@dataclass(frozen=True, slots=True)
class TileRect:
    x1: int
    y1: int
    x2: int
    y2: int

    @property
    def width(self) -> int:
        return max(0, self.x2 - self.x1)

    @property
    def height(self) -> int:
        return max(0, self.y2 - self.y1)


# Modes used by runtime / eval
TILE_MODES = (
    "none",  # full-frame only (baseline)
    "tiles4",
    "tiles6",
    "full_tiles4",
    "full_tiles6",
)


def parse_tile_mode(raw: str | None) -> str:
    m = (raw or "none").strip().lower().replace("-", "_")
    aliases = {
        "": "none",
        "off": "none",
        "full": "none",
        "4": "tiles4",
        "6": "tiles6",
        "full4": "full_tiles4",
        "full6": "full_tiles6",
        "full_4": "full_tiles4",
        "full_6": "full_tiles6",
    }
    m = aliases.get(m, m)
    if m not in TILE_MODES:
        return "none"
    return m


def grid_for_mode(mode: str) -> tuple[int, int] | None:
    """Return (cols, rows) for tile-only portion, or None if mode is full-frame only."""
    mode = parse_tile_mode(mode)
    if mode in {"tiles4", "full_tiles4"}:
        return (2, 2)
    if mode in {"tiles6", "full_tiles6"}:
        return (3, 2)  # landscape: more horizontal coverage for distant sidewalks
    return None


def includes_full_frame(mode: str) -> bool:
    mode = parse_tile_mode(mode)
    return mode in {"none", "full_tiles4", "full_tiles6"}


def make_overlapping_tiles(
    width: int,
    height: int,
    *,
    cols: int,
    rows: int,
    overlap: float = 0.2,
) -> list[TileRect]:
    """Axis-aligned overlapping tiles covering the full frame (SAHI-style steps)."""
    if width < 2 or height < 2:
        return [TileRect(0, 0, max(1, width), max(1, height))]
    cols = max(1, int(cols))
    rows = max(1, int(rows))
    overlap = float(min(0.45, max(0.0, overlap)))

    def _axis(length: int, n: int) -> list[tuple[int, int]]:
        if n <= 1:
            return [(0, length)]
        # Tile size grows with overlap so adjacent tiles share ~overlap * tile_size
        tile = int(math.ceil(length / (n - (n - 1) * overlap)))
        tile = min(max(tile, 1), length)
        if n == 1:
            return [(0, length)]
        step = (length - tile) / (n - 1)
        out: list[tuple[int, int]] = []
        for i in range(n):
            a = int(round(i * step))
            b = min(length, a + tile)
            if b - a < tile:
                a = max(0, b - tile)
            if i == n - 1:
                b = length
                a = max(0, b - tile)
            out.append((a, b))
        return out

    xs = _axis(width, cols)
    ys = _axis(height, rows)
    tiles = [TileRect(x1, y1, x2, y2) for y1, y2 in ys for x1, x2 in xs]
    return tiles


def offset_detections(dets: Iterable[RawDetection], ox: int, oy: int) -> list[RawDetection]:
    out: list[RawDetection] = []
    for d in dets:
        x1, y1, x2, y2 = d.bbox
        out.append(
            RawDetection(
                class_name=d.class_name,
                confidence=float(d.confidence),
                bbox=(float(x1 + ox), float(y1 + oy), float(x2 + ox), float(y2 + oy)),
            )
        )
    return out


def merge_detections(
    dets: Sequence[RawDetection],
    *,
    iou_thr: float = 0.45,
    class_floors: dict[str, float] | None = None,
) -> list[RawDetection]:
    """Class-aware NMS, then collapse confused bike/moto pairs."""
    floors = class_floors or {}
    kept: list[RawDetection] = []
    by_cls: dict[str, list[RawDetection]] = {}
    for d in dets:
        if d.class_name not in PRIMARY_CLASSES:
            continue
        floor = float(floors.get(d.class_name, 0.0))
        if d.confidence < floor:
            continue
        by_cls.setdefault(d.class_name, []).append(d)

    for _cls, group in by_cls.items():
        if not group:
            continue
        boxes = np.array([g.bbox for g in group], dtype=np.float32)
        scores = np.array([g.confidence for g in group], dtype=np.float32)
        order = _nms(boxes, scores, iou_thr)
        for j in order:
            kept.append(group[j])

    return _collapse_confused(kept, iou_thr=iou_thr)


def _collapse_confused(dets: list[RawDetection], *, iou_thr: float) -> list[RawDetection]:
    if len(dets) <= 1:
        return list(dets)
    suppressed = [False] * len(dets)
    for group in CONFUSED_CLASS_GROUPS:
        idxs = [i for i, d in enumerate(dets) if d.class_name in group]
        for a in idxs:
            if suppressed[a]:
                continue
            for b in idxs:
                if a == b or suppressed[b]:
                    continue
                if _iou_xyxy(dets[a].bbox, dets[b].bbox) < iou_thr:
                    continue
                prefer_a = (dets[a].confidence, dets[a].class_name == "bicycle") >= (
                    dets[b].confidence,
                    dets[b].class_name == "bicycle",
                )
                if prefer_a:
                    suppressed[b] = True
                else:
                    suppressed[a] = True
                    break
    return [d for i, d in enumerate(dets) if not suppressed[i]]


DetectFn = Callable[[np.ndarray], list[RawDetection]]


def run_tiled_detection(
    image_bgr: np.ndarray,
    detect_fn: DetectFn,
    *,
    mode: str = "full_tiles4",
    overlap: float = 0.2,
    merge_iou: float = 0.45,
    class_floors: dict[str, float] | None = None,
) -> tuple[list[RawDetection], dict[str, Any]]:
    """Run tiled (+ optional full-frame) detection; return merged dets + diagnostics."""
    h, w = image_bgr.shape[:2]
    mode = parse_tile_mode(mode)
    forwards = 0
    raw: list[RawDetection] = []
    tiles: list[TileRect] = []

    if mode == "none" or (includes_full_frame(mode) and grid_for_mode(mode) is None):
        forwards += 1
        raw.extend(detect_fn(image_bgr))
        merged = merge_detections(raw, iou_thr=merge_iou, class_floors=class_floors)
        return merged, {
            "mode": "none",
            "tiles": 0,
            "forward_passes": forwards,
            "pre_merge": len(raw),
            "post_merge": len(merged),
        }

    grid = grid_for_mode(mode)
    assert grid is not None
    cols, rows = grid
    tiles = make_overlapping_tiles(w, h, cols=cols, rows=rows, overlap=overlap)

    if includes_full_frame(mode):
        forwards += 1
        raw.extend(detect_fn(image_bgr))

    for t in tiles:
        crop = image_bgr[t.y1 : t.y2, t.x1 : t.x2]
        if crop.size == 0:
            continue
        forwards += 1
        crop_dets = detect_fn(crop)
        raw.extend(offset_detections(crop_dets, t.x1, t.y1))

    merged = merge_detections(raw, iou_thr=merge_iou, class_floors=class_floors)
    return merged, {
        "mode": mode,
        "tiles": len(tiles),
        "tile_rects": [(t.x1, t.y1, t.x2, t.y2) for t in tiles],
        "overlap": overlap,
        "forward_passes": forwards,
        "pre_merge": len(raw),
        "post_merge": len(merged),
        "include_full": includes_full_frame(mode),
    }
