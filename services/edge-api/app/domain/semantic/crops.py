"""Object crop extraction from original-resolution frames + YOLOX pixel boxes."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

DEFAULT_PAD_RATIO = 0.08
MIN_CROP_EDGE_PX = 24


@dataclass(frozen=True, slots=True)
class ObjectCrop:
    image_bgr: np.ndarray
    bbox_xyxy: tuple[int, int, int, int]
    crop_width: int
    crop_height: int
    pad_ratio: float


def clamp_bbox(
    bbox: tuple[float, float, float, float] | list[float],
    *,
    width: int,
    height: int,
    pad_ratio: float = DEFAULT_PAD_RATIO,
) -> tuple[int, int, int, int] | None:
    if width <= 0 or height <= 0:
        return None
    x1, y1, x2, y2 = (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))
    if x2 <= x1 or y2 <= y1:
        return None
    bw = x2 - x1
    bh = y2 - y1
    pad_x = bw * max(0.0, float(pad_ratio))
    pad_y = bh * max(0.0, float(pad_ratio))
    x1i = int(np.floor(x1 - pad_x))
    y1i = int(np.floor(y1 - pad_y))
    x2i = int(np.ceil(x2 + pad_x))
    y2i = int(np.ceil(y2 + pad_y))
    x1i = max(0, min(width - 1, x1i))
    y1i = max(0, min(height - 1, y1i))
    x2i = max(0, min(width, x2i))
    y2i = max(0, min(height, y2i))
    if x2i - x1i < MIN_CROP_EDGE_PX or y2i - y1i < MIN_CROP_EDGE_PX:
        return None
    return x1i, y1i, x2i, y2i


def extract_object_crop(
    image_bgr: np.ndarray,
    bbox: tuple[float, float, float, float] | list[float],
    *,
    pad_ratio: float = DEFAULT_PAD_RATIO,
) -> ObjectCrop | None:
    if image_bgr is None or image_bgr.size == 0:
        return None
    h, w = image_bgr.shape[:2]
    clamped = clamp_bbox(bbox, width=w, height=h, pad_ratio=pad_ratio)
    if clamped is None:
        return None
    x1, y1, x2, y2 = clamped
    crop = image_bgr[y1:y2, x1:x2]
    if crop.size == 0:
        return None
    return ObjectCrop(
        image_bgr=crop.copy(),
        bbox_xyxy=(x1, y1, x2, y2),
        crop_width=int(x2 - x1),
        crop_height=int(y2 - y1),
        pad_ratio=float(pad_ratio),
    )
