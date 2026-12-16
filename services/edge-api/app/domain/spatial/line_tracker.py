"""Line-crossing state machine — finite segment + trajectory intersection."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.domain.spatial.lines import (
    ENDPOINT_EPSILON,
    LINE_HYSTERESIS,
    MIN_MOVEMENT,
    RejectionReason,
    evaluate_crossing,
    line_side,
    normalize_line_points,
)
from app.domain.zones.geometry import Point

DEFAULT_MAX_GAP_SEC = 2.5


@dataclass(frozen=True, slots=True)
class LineCrossTransition:
    line_id: str
    direction: str  # a_to_b | b_to_a
    occurrence_id: str
    point: Point
    intersection: Point | None = None
    prev_point: Point | None = None
    rejection_reason: RejectionReason | None = None
    accepted: bool = True


@dataclass(frozen=True, slots=True)
class LineCrossDiagnostic:
    """Non-accepting evaluation for diagnostics overlays."""

    line_id: str
    rejection_reason: RejectionReason
    point: Point
    prev_point: Point | None = None
    direction: str | None = None


@dataclass(slots=True)
class _LineTrackState:
    last_side: float
    last_at: datetime
    last_point: Point
    last_cross_at: datetime | None = None
    initialized: bool = True


class LineCrossingTracker:
    """Per (camera, track, line) trajectory memory with finite-segment gates."""

    def __init__(
        self,
        *,
        min_cross_interval_sec: float = 0.4,
        max_gap_sec: float = DEFAULT_MAX_GAP_SEC,
        min_movement: float = MIN_MOVEMENT,
        endpoint_eps: float = ENDPOINT_EPSILON,
    ) -> None:
        self._states: dict[tuple[str, int, str], _LineTrackState] = {}
        self._min_cross_interval = min_cross_interval_sec
        self._max_gap_sec = max_gap_sec
        self._min_movement = min_movement
        self._endpoint_eps = endpoint_eps
        self._last_rejections: list[LineCrossDiagnostic] = []

    @property
    def last_rejections(self) -> list[LineCrossDiagnostic]:
        return list(self._last_rejections)

    def update(
        self,
        *,
        camera_id: str,
        track_id: int,
        line_id: str,
        points: list[list[float]],
        point: Point,
        at: datetime,
        observed: bool = True,
        required_direction: str | None = None,
        edge_slack: float = 0.0,
    ) -> LineCrossTransition | None:
        self._last_rejections = []
        if not observed:
            self._last_rejections.append(
                LineCrossDiagnostic(
                    line_id=line_id,
                    rejection_reason="unconfirmed_track",
                    point=point,
                )
            )
            return None

        a, b = normalize_line_points(points)
        side = line_side(point, a, b)
        key = (camera_id, track_id, line_id)
        prev = self._states.get(key)
        if prev is None:
            self._states[key] = _LineTrackState(last_side=side, last_at=at, last_point=point)
            if abs(side) < LINE_HYSTERESIS:
                self._last_rejections.append(
                    LineCrossDiagnostic(
                        line_id=line_id,
                        rejection_reason="init_on_line",
                        point=point,
                    )
                )
            return None

        gap = (at - prev.last_at).total_seconds()
        if gap > self._max_gap_sec:
            self._states[key] = _LineTrackState(last_side=side, last_at=at, last_point=point)
            self._last_rejections.append(
                LineCrossDiagnostic(
                    line_id=line_id,
                    rejection_reason="gap_too_large",
                    point=point,
                    prev_point=prev.last_point,
                )
            )
            return None

        # Near-line samples must NOT overwrite the last clear anchor — otherwise a
        # gradual crawl poisons prev_side into the hysteresis band and real flips
        # are rejected as jitter forever.
        if abs(side) < LINE_HYSTERESIS:
            prev.last_at = at
            self._last_rejections.append(
                LineCrossDiagnostic(
                    line_id=line_id,
                    rejection_reason="jitter",
                    point=point,
                    prev_point=prev.last_point,
                )
            )
            return None

        candidate = evaluate_crossing(
            prev.last_point,
            point,
            a,
            b,
            required_direction=required_direction,
            min_movement=self._min_movement,
            endpoint_eps=self._endpoint_eps,
            edge_slack=float(edge_slack or 0.0),
        )

        prev_point = prev.last_point
        prev.last_at = at
        # Advance clear-side anchor whether or not this frame accepted a cross.
        prev.last_side = side
        prev.last_point = point

        if not candidate.accepted:
            reason = candidate.rejection_reason or "jitter"
            self._last_rejections.append(
                LineCrossDiagnostic(
                    line_id=line_id,
                    rejection_reason=reason,
                    point=point,
                    prev_point=prev_point,
                    direction=candidate.direction or None,
                )
            )
            return None

        if prev.last_cross_at is not None:
            dt = (at - prev.last_cross_at).total_seconds()
            if dt < self._min_cross_interval:
                self._last_rejections.append(
                    LineCrossDiagnostic(
                        line_id=line_id,
                        rejection_reason="duplicate",
                        point=point,
                        prev_point=prev_point,
                        direction=candidate.direction,
                    )
                )
                return None

        prev.last_cross_at = at
        occ = f"cross:{camera_id}:{track_id}:{line_id}:{candidate.direction}:{at.isoformat()}"
        return LineCrossTransition(
            line_id=line_id,
            direction=candidate.direction,
            occurrence_id=occ,
            point=point,
            intersection=candidate.intersection,
            prev_point=prev_point,
            accepted=True,
        )

    def clear(self) -> None:
        self._states.clear()
        self._last_rejections = []

    def clear_camera(self, camera_id: str) -> None:
        self._states = {k: v for k, v in self._states.items() if k[0] != camera_id}
