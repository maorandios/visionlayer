"""Estimated spatial reference points (not measured ground truth).

Person / vehicle both use bbox lower-center as the primary contact estimate.
Vehicle "stabilized" point is a temporal EMA of that same lower-center — no
arbitrary dimensional offsets. Geometry kind is always ``estimated``.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from app.domain.vision_taxonomy import family_of
from app.domain.zones.geometry import Point, bbox_bottom_center, normalize_point

GeometryKind = Literal["estimated", "measured"]


@dataclass(frozen=True, slots=True)
class ReferencePoint:
    raw: Point  # normalized
    stabilized: Point  # normalized
    geometry_kind: GeometryKind = "estimated"
    family: str | None = None


def raw_reference_point(
    bbox: Sequence[float],
    frame_size: Sequence[int | float],
    *,
    object_class: str | None = None,
) -> Point:
    """Canonical raw contact estimate: lower-center of the bbox (all families)."""
    _ = object_class  # reserved for future measured/homography geometry
    return normalize_point(bbox_bottom_center(bbox), frame_size)


def stabilize_point(
    previous: Point | None,
    current: Point,
    *,
    alpha: float = 0.45,
    jump_threshold: float = 0.04,
) -> Point:
    """Light EMA to reduce bbox jitter without large lag (3–30 FPS friendly).

    Large inter-observation jumps (fast motion / sparse FPS) trust the new
    observation so finite segment crossings are not delayed across the line.
    """
    if previous is None:
        return current
    dx = current[0] - previous[0]
    dy = current[1] - previous[1]
    dist = (dx * dx + dy * dy) ** 0.5
    a = min(1.0, max(0.05, float(alpha)))
    if dist >= jump_threshold:
        # Adaptive: mostly follow the new observation on real motion.
        a = max(a, 0.85)
    return (previous[0] * (1 - a) + current[0] * a, previous[1] * (1 - a) + current[1] * a)


def build_reference(
    bbox: Sequence[float],
    frame_size: Sequence[int | float],
    *,
    object_class: str | None = None,
    previous_stabilized: Point | None = None,
    alpha: float | None = None,
) -> ReferencePoint:
    raw = raw_reference_point(bbox, frame_size, object_class=object_class)
    fam = family_of(object_class)
    # Slightly stronger smoothing for vehicles (larger boxes jitter more in height).
    if alpha is None:
        alpha = 0.35 if fam == "VEHICLE" else 0.5
    stab = stabilize_point(previous_stabilized, raw, alpha=alpha)
    return ReferencePoint(raw=raw, stabilized=stab, geometry_kind="estimated", family=fam)
