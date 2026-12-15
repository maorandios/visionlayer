"""Canonical spatial coordinate transforms (source-frame ↔ normalized ↔ preview).

Spatial engines MUST use normalized source-frame coordinates (0–1).
Display/SVG overlays convert explicitly — never feed CSS pixels into rules.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class FrameSize:
    width: float
    height: float

    def as_tuple(self) -> tuple[float, float]:
        return (float(self.width), float(self.height))


@dataclass(frozen=True, slots=True)
class LetterboxSpec:
    """Megvii-style letterbox: scale by min ratio, paste top-left, pad 114."""

    src_w: float
    src_h: float
    input_w: float
    input_h: float

    @property
    def ratio(self) -> float:
        return min(self.input_h / max(self.src_h, 1e-9), self.input_w / max(self.src_w, 1e-9))

    @property
    def resized_w(self) -> float:
        return self.src_w * self.ratio

    @property
    def resized_h(self) -> float:
        return self.src_h * self.ratio


def pixel_to_normalized(x: float, y: float, frame: FrameSize | tuple[float, float]) -> tuple[float, float]:
    w, h = (frame.width, frame.height) if isinstance(frame, FrameSize) else (float(frame[0]), float(frame[1]))
    if w <= 0 or h <= 0:
        raise ValueError("frame size must be positive")
    return (float(x) / w, float(y) / h)


def normalized_to_pixel(
    nx: float,
    ny: float,
    frame: FrameSize | tuple[float, float],
) -> tuple[float, float]:
    w, h = (frame.width, frame.height) if isinstance(frame, FrameSize) else (float(frame[0]), float(frame[1]))
    if w <= 0 or h <= 0:
        raise ValueError("frame size must be positive")
    return (float(nx) * w, float(ny) * h)


def letterbox_to_source(x: float, y: float, spec: LetterboxSpec) -> tuple[float, float]:
    """Undo YOLOX letterbox (boxes already divided by ratio in detector — keep for tests)."""
    r = spec.ratio
    if r <= 0:
        raise ValueError("invalid letterbox ratio")
    return (float(x) / r, float(y) / r)


def source_to_letterbox(x: float, y: float, spec: LetterboxSpec) -> tuple[float, float]:
    return (float(x) * spec.ratio, float(y) * spec.ratio)


def normalized_to_preview(
    nx: float,
    ny: float,
    *,
    preview_w: float = 640.0,
    preview_h: float = 360.0,
) -> tuple[float, float]:
    """Map normalized source coords into the ops SVG viewBox (stretch mapping)."""
    return (float(nx) * preview_w, float(ny) * preview_h)


def preview_to_normalized(
    px: float,
    py: float,
    *,
    preview_w: float = 640.0,
    preview_h: float = 360.0,
) -> tuple[float, float]:
    if preview_w <= 0 or preview_h <= 0:
        raise ValueError("preview size must be positive")
    return (float(px) / preview_w, float(py) / preview_h)


def roundtrip_ok(
    x: float,
    y: float,
    frame: FrameSize,
    *,
    atol: float = 1e-6,
) -> bool:
    nx, ny = pixel_to_normalized(x, y, frame)
    rx, ry = normalized_to_pixel(nx, ny, frame)
    return abs(rx - x) <= atol and abs(ry - y) <= atol
