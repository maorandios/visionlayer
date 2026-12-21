"""Replaceable object trackers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from detectors.base import RawDetection


@dataclass(frozen=True, slots=True)
class TrackedDetection:
    class_name: str
    confidence: float
    bbox: tuple[float, float, float, float]
    track_id: int
    raw_class: str | None = None
    stabilized_class: str | None = None
    object_family: str | None = None
    tracking_state: str = "tracked"
    observed: bool = True  # False for pure predictions (must not confirm spatial events)
    first_seen_timestamp: float | None = None
    last_observed_timestamp: float | None = None
    observation_age: int = 0
    is_observed: bool = True
    is_predicted: bool = False
    trajectory_history: tuple[tuple[float, float, float], ...] = field(default_factory=tuple)


class Tracker(Protocol):
    """Generic tracker interface — Product Layer must not depend on ByteTrack internals."""

    def update(
        self,
        detections: list[RawDetection],
        *,
        frame_size: tuple[int, int] | None = None,
        timestamp: float | None = None,
        frame: Any | None = None,
    ) -> list[TrackedDetection]: ...

    def reset(self) -> None: ...

    @property
    def name(self) -> str: ...
