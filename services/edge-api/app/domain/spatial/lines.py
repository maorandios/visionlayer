"""Finite line-segment crossing geometry with trajectory intersection.

A user-defined line is the finite segment A→B. Side-of-line alone (infinite line)
is NOT sufficient — the confirmed movement segment must intersect AB.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from app.domain.zones.geometry import Point, bbox_bottom_center, normalize_point

# Minimum |side| to treat a point as clearly on one side.
# ``line_side`` returns signed *perpendicular distance* in normalized frame units
# (cross-product divided by segment length) so short user lines are not
# disproportionately strict.
LINE_HYSTERESIS = 0.006
# Explicit endpoint tolerance on parametric t∈[0,1] (small + tested).
# Keep tight: lane-specific short lines must not count adjacent lanes.
ENDPOINT_EPSILON = 0.03
# Object-size endpoint expansion is disabled in the live pipeline (always 0).
# A vehicle-width slack made short right-lane lines fire for left-lane traffic.
MAX_EDGE_SLACK = 0.0
# Minimum normalized movement between clear observations to accept a cross.
# Kept low for ~10 FPS gradual approaches; jitter is gated by hysteresis instead.
MIN_MOVEMENT = 0.0015

RejectionReason = Literal[
    "outside_segment",
    "insufficient_movement",
    "wrong_direction",
    "gap_too_large",
    "unconfirmed_track",
    "jitter",
    "duplicate",
    "no_side_flip",
    "init_on_line",
]


@dataclass(frozen=True, slots=True)
class CrossingCandidate:
    direction: str  # a_to_b | b_to_a
    intersection: Point
    prev_point: Point
    curr_point: Point
    accepted: bool
    rejection_reason: RejectionReason | None = None


def line_side(point: Point, a: Point, b: Point) -> float:
    """Signed perpendicular distance to directed line a→b. >0 left, <0 right.

    Normalized by segment length so hysteresis is independent of how short the
    user drew the counting line. Degenerate segments fall back to raw cross product.
    """
    ax, ay = a
    bx, by = b
    px, py = point
    cross = (bx - ax) * (py - ay) - (by - ay) * (px - ax)
    length = ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5
    if length < 1e-9:
        return cross
    return cross / length


def normalize_line_points(points: Sequence[Sequence[float]]) -> tuple[Point, Point]:
    if len(points) < 2:
        raise ValueError("line requires two points")
    a = (float(points[0][0]), float(points[0][1]))
    b = (float(points[1][0]), float(points[1][1]))
    return a, b


def detection_point_normalized(
    bbox: Sequence[float],
    frame_size: Sequence[int | float],
) -> Point:
    return normalize_point(bbox_bottom_center(bbox), frame_size)


def crossing_direction(prev_side: float, curr_side: float) -> str | None:
    """Return a_to_b or b_to_a when signs flip across hysteresis band."""
    if abs(prev_side) < LINE_HYSTERESIS or abs(curr_side) < LINE_HYSTERESIS:
        return None
    if prev_side > 0 and curr_side < 0:
        return "a_to_b"
    if prev_side < 0 and curr_side > 0:
        return "b_to_a"
    return None


def direction_matches(actual: str, required: str | None) -> bool:
    want = (required or "any").lower()
    if want in {"", "any"}:
        return True
    return actual == want


def segment_intersection(
    p0: Point,
    p1: Point,
    a: Point,
    b: Point,
    *,
    endpoint_eps: float = ENDPOINT_EPSILON,
) -> Point | None:
    """Intersection of movement segment p0→p1 with finite line segment a→b.

    Returns the intersection point if both parametric parameters lie in
    [0-eps, 1+eps]. Infinite-line crossings beyond the endpoints return None.
    """
    params = _segment_intersection_params(p0, p1, a, b)
    if params is None:
        return None
    t, u, hit = params
    lo, hi = -endpoint_eps, 1.0 + endpoint_eps
    if not (lo <= t <= hi and lo <= u <= hi):
        return None
    return hit


def _segment_intersection_params(
    p0: Point,
    p1: Point,
    a: Point,
    b: Point,
) -> tuple[float, float, Point] | None:
    """Raw parametric intersection (t on p0→p1, u on a→b) or None if parallel."""
    x1, y1 = p0
    x2, y2 = p1
    x3, y3 = a
    x4, y4 = b
    den = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(den) < 1e-12:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / den
    u = ((x1 - x3) * (y1 - y2) - (y1 - y3) * (x1 - x2)) / den
    return t, u, (x1 + t * (x2 - x1), y1 + t * (y2 - y1))


def point_to_segment_distance(point: Point, a: Point, b: Point) -> float:
    """Euclidean distance from point to the closest location on finite segment AB."""
    ax, ay = a
    bx, by = b
    px, py = point
    abx, aby = bx - ax, by - ay
    ab2 = abx * abx + aby * aby
    if ab2 < 1e-18:
        return ((px - ax) ** 2 + (py - ay) ** 2) ** 0.5
    t = max(0.0, min(1.0, ((px - ax) * abx + (py - ay) * aby) / ab2))
    qx, qy = ax + t * abx, ay + t * aby
    return ((px - qx) ** 2 + (py - qy) ** 2) ** 0.5


def edge_slack_from_bbox(
    bbox: Sequence[float],
    frame_size: Sequence[int | float],
    *,
    max_slack: float = MAX_EDGE_SLACK,
) -> float:
    """Return endpoint expansion for finite-segment crossing.

    Always 0 in production: expanding by vehicle width caused left-lane cars to
    trigger right-lane-only counting lines (infinite-line side flip + near miss).
    ``bbox`` / ``frame_size`` retained for call-site compatibility.
    """
    _ = bbox, frame_size, max_slack
    return 0.0


def evaluate_crossing(
    prev_point: Point,
    curr_point: Point,
    a: Point,
    b: Point,
    *,
    required_direction: str | None = None,
    min_movement: float = MIN_MOVEMENT,
    endpoint_eps: float = ENDPOINT_EPSILON,
    edge_slack: float = 0.0,
) -> CrossingCandidate:
    """Decide whether prev→curr is a confirmed finite-segment crossing."""
    dx = curr_point[0] - prev_point[0]
    dy = curr_point[1] - prev_point[1]
    dist = (dx * dx + dy * dy) ** 0.5
    if dist < min_movement:
        return CrossingCandidate(
            direction="",
            intersection=curr_point,
            prev_point=prev_point,
            curr_point=curr_point,
            accepted=False,
            rejection_reason="insufficient_movement",
        )

    prev_side = line_side(prev_point, a, b)
    curr_side = line_side(curr_point, a, b)
    direction = crossing_direction(prev_side, curr_side)
    if direction is None:
        reason: RejectionReason = "jitter" if (
            abs(prev_side) < LINE_HYSTERESIS or abs(curr_side) < LINE_HYSTERESIS
        ) else "no_side_flip"
        return CrossingCandidate(
            direction="",
            intersection=curr_point,
            prev_point=prev_point,
            curr_point=curr_point,
            accepted=False,
            rejection_reason=reason,
        )

    hit = segment_intersection(prev_point, curr_point, a, b, endpoint_eps=endpoint_eps)
    if hit is None:
        # Near-miss past an endpoint: real side flip whose infinite-line hit lies
        # within object-sized slack of AB (multi-object / short counting lines).
        slack = max(0.0, float(edge_slack))
        near = None
        if slack > 0:
            params = _segment_intersection_params(prev_point, curr_point, a, b)
            if params is not None:
                t, _u, cand_hit = params
                lo, hi = -endpoint_eps, 1.0 + endpoint_eps
                if lo <= t <= hi and point_to_segment_distance(cand_hit, a, b) <= slack:
                    near = cand_hit
        if near is None:
            return CrossingCandidate(
                direction=direction,
                intersection=curr_point,
                prev_point=prev_point,
                curr_point=curr_point,
                accepted=False,
                rejection_reason="outside_segment",
            )
        hit = near

    if required_direction and not direction_matches(direction, required_direction):
        return CrossingCandidate(
            direction=direction,
            intersection=hit,
            prev_point=prev_point,
            curr_point=curr_point,
            accepted=False,
            rejection_reason="wrong_direction",
        )

    return CrossingCandidate(
        direction=direction,
        intersection=hit,
        prev_point=prev_point,
        curr_point=curr_point,
        accepted=True,
        rejection_reason=None,
    )
