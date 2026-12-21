"""Per-track trajectory reliability using source timestamps."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from math import hypot

from app.domain.zones.geometry import Point

_MAX_POINTS = 32


@dataclass(slots=True)
class TrajectoryObservation:
    timestamp: float
    raw: Point
    stabilized: Point
    bbox: tuple[float, float, float, float]
    observed: bool
    predicted: bool = False


@dataclass(slots=True)
class TrajectoryReliability:
    observations: deque[TrajectoryObservation] = field(default_factory=lambda: deque(maxlen=_MAX_POINTS))
    last_confirmed_timestamp: float | None = None
    last_gap_sec: float = 0.0
    continuity: str = "new"  # new | continuous | gap | recovered | lost
    direction_consistency: float = 1.0
    observed_displacement: float = 0.0
    occluded: bool = False

    def motion_vector(self) -> tuple[float, float] | None:
        pts = [o for o in self.observations if o.observed]
        if len(pts) < 2:
            return None
        a, b = pts[-2], pts[-1]
        dt = max(1e-3, b.timestamp - a.timestamp)
        return ((b.stabilized[0] - a.stabilized[0]) / dt, (b.stabilized[1] - a.stabilized[1]) / dt)


class TrajectoryReliabilityStore:
    """Bounded trajectory state isolated per camera."""

    def __init__(self, *, max_gap_sec: float = 2.5) -> None:
        self.max_gap_sec = float(max_gap_sec)
        self._tracks: dict[tuple[str, int], TrajectoryReliability] = {}

    def observe(
        self,
        *,
        camera_id: str,
        track_id: int,
        timestamp: float,
        raw: Point,
        stabilized: Point,
        bbox: tuple[float, float, float, float],
        observed: bool,
    ) -> TrajectoryReliability:
        key = (camera_id, int(track_id))
        state = self._tracks.get(key)
        if state is None:
            state = TrajectoryReliability()
            self._tracks[key] = state
        if not observed:
            # Predicted positions may be stored for diagnostics only.
            state.observations.append(
                TrajectoryObservation(
                    timestamp=float(timestamp),
                    raw=raw,
                    stabilized=stabilized,
                    bbox=bbox,
                    observed=False,
                    predicted=True,
                )
            )
            state.occluded = True
            state.continuity = "gap"
            return state

        if state.last_confirmed_timestamp is not None:
            gap = float(timestamp) - float(state.last_confirmed_timestamp)
            state.last_gap_sec = gap
            if gap > self.max_gap_sec:
                state.observations.clear()
                state.continuity = "lost"
            elif gap > 0.45:
                state.continuity = "gap"
                state.occluded = True
            else:
                state.continuity = "continuous"
                state.occluded = False
        state.observations.append(
            TrajectoryObservation(
                timestamp=float(timestamp),
                raw=raw,
                stabilized=stabilized,
                bbox=bbox,
                observed=True,
            )
        )
        pts = [o for o in state.observations if o.observed]
        if len(pts) >= 2:
            state.observed_displacement = hypot(
                pts[-1].stabilized[0] - pts[0].stabilized[0],
                pts[-1].stabilized[1] - pts[0].stabilized[1],
            )
        if len(pts) >= 3:
            v1 = (pts[-2].stabilized[0] - pts[-3].stabilized[0], pts[-2].stabilized[1] - pts[-3].stabilized[1])
            v2 = (pts[-1].stabilized[0] - pts[-2].stabilized[0], pts[-1].stabilized[1] - pts[-2].stabilized[1])
            n1 = hypot(*v1)
            n2 = hypot(*v2)
            if n1 > 1e-6 and n2 > 1e-6:
                state.direction_consistency = max(-1.0, min(1.0, (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)))
        state.last_confirmed_timestamp = float(timestamp)
        return state

    def get(self, camera_id: str, track_id: int) -> TrajectoryReliability | None:
        return self._tracks.get((camera_id, int(track_id)))

    def mark_recovered(self, camera_id: str, track_id: int) -> None:
        state = self._tracks.get((camera_id, int(track_id)))
        if state is not None:
            state.continuity = "recovered"
            state.occluded = False

    def clear_camera(self, camera_id: str) -> None:
        self._tracks = {k: v for k, v in self._tracks.items() if k[0] != camera_id}

    def size(self) -> int:
        return len(self._tracks)
