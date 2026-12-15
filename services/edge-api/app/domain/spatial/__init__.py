"""Spatial event types — intermediate layer between tracking and rules."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

SpatialKind = Literal[
    "zone_enter",
    "zone_exit",
    "zone_presence",
    "appeared_inside",
    "track_lost",
    "line_cross",
    "dwell_threshold_reached",
]


@dataclass(frozen=True, slots=True)
class SpatialEvent:
    kind: SpatialKind
    camera_id: str
    track_id: int
    object_class: str
    confidence: float
    timestamp: datetime
    zone_id: str | None = None
    line_id: str | None = None
    direction: str | None = None  # any | a_to_b | b_to_a
    duration_seconds: float | None = None
    point: tuple[float, float] | None = None  # normalized stabilized
    occurrence_id: str = ""  # stable dedupe key for this transition
    # Phase 3.3.5A diagnostic / identity fields
    object_family: str | None = None
    stabilized_class: str | None = None
    raw_class: str | None = None
    geometry_id: str | None = None
    geometry_snapshot: list[list[float]] | None = None
    frame_seq: int | None = None
    prev_point: tuple[float, float] | None = None
    intersection_point: tuple[float, float] | None = None
    trajectory: tuple[tuple[float, float], ...] = ()
    observation_valid: bool = True
    confirmation_reason: str | None = None
    rejection_reason: str | None = None
    geometry_kind: str = "estimated"

    def diagnostic_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "camera_id": self.camera_id,
            "track_id": self.track_id,
            "object_class": self.object_class,
            "object_family": self.object_family,
            "stabilized_class": self.stabilized_class or self.object_class,
            "raw_class": self.raw_class,
            "zone_id": self.zone_id,
            "line_id": self.line_id,
            "direction": self.direction,
            "point": self.point,
            "prev_point": self.prev_point,
            "intersection_point": self.intersection_point,
            "frame_seq": self.frame_seq,
            "trajectory": list(self.trajectory),
            "confirmation_reason": self.confirmation_reason,
            "rejection_reason": self.rejection_reason,
            "geometry_kind": self.geometry_kind,
            "occurrence_id": self.occurrence_id,
        }
