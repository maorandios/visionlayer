"""Bounded per-track spatial history for trajectory-based reasoning."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime
from math import hypot

from app.domain.zones.geometry import Point

DEFAULT_MAX_POINTS = 32
DEFAULT_MAX_GAP_SEC = 2.5


@dataclass(slots=True)
class TrajectorySample:
    raw: Point
    stabilized: Point
    at: datetime
    frame_seq: int | None = None
    valid: bool = True


@dataclass(slots=True)
class TrackTrajectory:
    samples: deque[TrajectorySample] = field(default_factory=lambda: deque(maxlen=DEFAULT_MAX_POINTS))
    last_at: datetime | None = None

    def append(self, sample: TrajectorySample, *, max_gap_sec: float = DEFAULT_MAX_GAP_SEC) -> None:
        if self.last_at is not None:
            gap = (sample.at - self.last_at).total_seconds()
            if gap > max_gap_sec:
                # Do not fabricate motion across long gaps — reset history.
                self.samples.clear()
        self.samples.append(sample)
        self.last_at = sample.at

    def last_valid(self) -> TrajectorySample | None:
        for s in reversed(self.samples):
            if s.valid:
                return s
        return None

    def previous_valid(self) -> TrajectorySample | None:
        found = 0
        for s in reversed(self.samples):
            if not s.valid:
                continue
            found += 1
            if found == 2:
                return s
        return None

    def movement_vector(self) -> tuple[float, float] | None:
        cur = self.last_valid()
        prev = self.previous_valid()
        if cur is None or prev is None:
            return None
        return (cur.stabilized[0] - prev.stabilized[0], cur.stabilized[1] - prev.stabilized[1])

    def movement_distance(self) -> float:
        v = self.movement_vector()
        if v is None:
            return 0.0
        return hypot(v[0], v[1])

    def recent_points(self, n: int = 8) -> list[Point]:
        pts = [s.stabilized for s in self.samples if s.valid]
        return pts[-n:]


class TrajectoryStore:
    """Per (camera, track) trajectory buffers with TTL cleanup."""

    def __init__(
        self,
        *,
        max_points: int = DEFAULT_MAX_POINTS,
        max_gap_sec: float = DEFAULT_MAX_GAP_SEC,
        stale_sec: float = 8.0,
    ) -> None:
        self._max_points = max_points
        self._max_gap_sec = max_gap_sec
        self._stale_sec = stale_sec
        self._tracks: dict[tuple[str, int], TrackTrajectory] = {}

    def observe(
        self,
        *,
        camera_id: str,
        track_id: int,
        raw: Point,
        stabilized: Point,
        at: datetime,
        frame_seq: int | None = None,
        valid: bool = True,
    ) -> TrackTrajectory:
        key = (camera_id, track_id)
        traj = self._tracks.get(key)
        if traj is None:
            traj = TrackTrajectory(samples=deque(maxlen=self._max_points))
            self._tracks[key] = traj
        traj.append(
            TrajectorySample(raw=raw, stabilized=stabilized, at=at, frame_seq=frame_seq, valid=valid),
            max_gap_sec=self._max_gap_sec,
        )
        return traj

    def get(self, camera_id: str, track_id: int) -> TrackTrajectory | None:
        return self._tracks.get((camera_id, track_id))

    def clear(self) -> None:
        self._tracks.clear()

    def clear_camera(self, camera_id: str) -> None:
        self._tracks = {k: v for k, v in self._tracks.items() if k[0] != camera_id}

    def expire_stale(self, *, camera_id: str, now: datetime) -> None:
        for key in list(self._tracks.keys()):
            if key[0] != camera_id:
                continue
            traj = self._tracks[key]
            if traj.last_at is None:
                continue
            if (now - traj.last_at).total_seconds() > self._stale_sec:
                del self._tracks[key]
