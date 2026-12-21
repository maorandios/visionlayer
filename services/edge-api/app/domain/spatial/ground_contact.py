"""Ground-contact estimation for spatial processing.

All points stay in normalized source-frame coordinates. These are estimated
image contacts, not calibrated real-world ground coordinates.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from math import hypot
from typing import Literal

from app.domain.spatial.reference_point import raw_reference_point, stabilize_point
from app.domain.vision_taxonomy import family_of
from app.domain.zones.geometry import Point

StrategyName = Literal[
    "ema",
    "median",
    "timestamp_adaptive",
    "motion_consistent",
    "bbox_stable",
    "combined",
]

STRATEGIES: tuple[StrategyName, ...] = (
    "ema",
    "median",
    "timestamp_adaptive",
    "motion_consistent",
    "bbox_stable",
    "combined",
)


@dataclass(frozen=True, slots=True)
class GroundContactEstimate:
    raw_reference_point: Point
    stabilized_reference_point: Point
    estimated_ground_contact: Point
    timestamp: float
    observation_validity: bool
    observation_age: int
    reference_point_uncertainty: float
    bbox_stability: float
    motion_consistency: float
    is_observed: bool
    is_predicted: bool
    strategy: str
    family: str | None = None


@dataclass
class _TrackMemory:
    raw_hist: deque[Point]
    stab_hist: deque[Point]
    bbox_hist: deque[tuple[float, float, float, float]]
    last_ts: float | None = None
    last_contact: Point | None = None
    last_velocity: tuple[float, float] = (0.0, 0.0)
    age: int = 0
    median_height: float | None = None


class GroundContactEstimator:
    """Per-camera, per-track ground-contact estimator."""

    def __init__(self, *, strategy: StrategyName = "ema", history: int = 7) -> None:
        if strategy not in STRATEGIES:
            raise ValueError(f"unknown ground-contact strategy: {strategy}")
        self.strategy = strategy
        self._history = max(3, int(history))
        self._tracks: dict[tuple[str, int], _TrackMemory] = {}

    def reset(self, camera_id: str | None = None) -> None:
        if camera_id is None:
            self._tracks.clear()
            return
        self._tracks = {k: v for k, v in self._tracks.items() if k[0] != camera_id}

    def estimate(
        self,
        *,
        camera_id: str,
        track_id: int,
        bbox: tuple[float, float, float, float] | list[float],
        frame_size: tuple[int, int] | list[int],
        timestamp: float,
        object_class: str | None = None,
        observed: bool = True,
    ) -> GroundContactEstimate:
        raw = raw_reference_point(bbox, frame_size, object_class=object_class)
        key = (camera_id, int(track_id))
        mem = self._tracks.get(key)
        if mem is None:
            mem = _TrackMemory(
                raw_hist=deque(maxlen=self._history),
                stab_hist=deque(maxlen=self._history),
                bbox_hist=deque(maxlen=self._history),
            )
            self._tracks[key] = mem

        box = (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))
        height = max(1.0, box[3] - box[1])
        width = max(1.0, box[2] - box[0])
        family = family_of(object_class)
        dt = None if mem.last_ts is None else max(1e-3, float(timestamp) - float(mem.last_ts))
        bbox_stability = self._bbox_stability(mem, height, width)
        motion_consistency = self._motion_consistency(mem, raw, dt)
        contact = self._apply_strategy(
            mem,
            raw=raw,
            bbox=box,
            family=family,
            dt=dt,
            bbox_stability=bbox_stability,
            motion_consistency=motion_consistency,
        )
        uncertainty = self._uncertainty(raw, contact, bbox_stability, motion_consistency, observed)

        mem.raw_hist.append(raw)
        mem.stab_hist.append(contact)
        mem.bbox_hist.append(box)
        if mem.last_contact is not None and dt:
            mem.last_velocity = (
                (contact[0] - mem.last_contact[0]) / dt,
                (contact[1] - mem.last_contact[1]) / dt,
            )
        if mem.median_height is None:
            mem.median_height = height
        else:
            mem.median_height = 0.8 * mem.median_height + 0.2 * height
        mem.last_contact = contact
        mem.last_ts = float(timestamp)
        mem.age += 1

        return GroundContactEstimate(
            raw_reference_point=raw,
            stabilized_reference_point=contact,
            estimated_ground_contact=contact,
            timestamp=float(timestamp),
            observation_validity=bool(observed),
            observation_age=mem.age,
            reference_point_uncertainty=uncertainty,
            bbox_stability=bbox_stability,
            motion_consistency=motion_consistency,
            is_observed=bool(observed),
            is_predicted=not bool(observed),
            strategy=self.strategy,
            family=family,
        )

    def _apply_strategy(
        self,
        mem: _TrackMemory,
        *,
        raw: Point,
        bbox: tuple[float, float, float, float],
        family: str | None,
        dt: float | None,
        bbox_stability: float,
        motion_consistency: float,
    ) -> Point:
        if mem.last_contact is None:
            return raw

        if self.strategy == "ema":
            alpha = 0.35 if family == "VEHICLE" else 0.5
            return stabilize_point(mem.last_contact, raw, alpha=alpha)

        if self.strategy == "median":
            pts = list(mem.raw_hist) + [raw]
            xs = sorted(p[0] for p in pts)
            ys = sorted(p[1] for p in pts)
            mid = len(pts) // 2
            return (xs[mid], ys[mid])

        if self.strategy == "timestamp_adaptive":
            step = 0.12 if dt is None else min(0.35, max(0.04, dt))
            alpha = min(0.92, 0.35 + step)
            if family == "VEHICLE":
                alpha = min(alpha, 0.80)
            return stabilize_point(mem.last_contact, raw, alpha=alpha, jump_threshold=0.035)

        if self.strategy == "motion_consistent":
            predicted = (
                mem.last_contact[0] + mem.last_velocity[0] * (dt or 0.0),
                mem.last_contact[1] + mem.last_velocity[1] * (dt or 0.0),
            )
            jump = hypot(raw[0] - mem.last_contact[0], raw[1] - mem.last_contact[1])
            if jump > 0.045 and motion_consistency < 0.45:
                return (
                    0.70 * predicted[0] + 0.30 * raw[0],
                    0.70 * predicted[1] + 0.30 * raw[1],
                )
            return stabilize_point(
                mem.last_contact, raw, alpha=0.55 if family != "VEHICLE" else 0.40
            )

        if self.strategy == "bbox_stable":
            held = self._hold_contact_if_box_changed(mem, raw, bbox, family)
            return stabilize_point(
                mem.last_contact, held, alpha=0.50 if family != "VEHICLE" else 0.38
            )

        held = self._hold_contact_if_box_changed(mem, raw, bbox, family)
        pts = list(mem.raw_hist) + [held]
        xs = sorted(p[0] for p in pts)
        ys = sorted(p[1] for p in pts)
        mid = len(pts) // 2
        median = (xs[mid], ys[mid])
        if bbox_stability < 0.55 or motion_consistency < 0.40:
            return (
                0.65 * mem.last_contact[0] + 0.35 * median[0],
                0.65 * mem.last_contact[1] + 0.35 * median[1],
            )
        return stabilize_point(
            mem.last_contact, median, alpha=0.60 if family != "VEHICLE" else 0.45
        )

    def _hold_contact_if_box_changed(
        self,
        mem: _TrackMemory,
        raw: Point,
        bbox: tuple[float, float, float, float],
        family: str | None,
    ) -> Point:
        if mem.last_contact is None or mem.median_height is None:
            return raw
        height = max(1.0, bbox[3] - bbox[1])
        shrink = height / max(mem.median_height, 1.0)
        if shrink < 0.78:
            lateral = abs(raw[0] - mem.last_contact[0])
            if lateral < 0.03:
                # Feet or wheels can disappear while the visible top stays.
                # Hold the previous contact y; do not invent a new ground point.
                _ = family
                return (raw[0], mem.last_contact[1])
        return raw

    def _bbox_stability(self, mem: _TrackMemory, height: float, width: float) -> float:
        if not mem.bbox_hist:
            return 1.0
        prev = mem.bbox_hist[-1]
        ph = max(1.0, prev[3] - prev[1])
        pw = max(1.0, prev[2] - prev[0])
        dh = abs(height - ph) / ph
        dw = abs(width - pw) / pw
        return float(max(0.0, 1.0 - min(1.0, 0.5 * (dh + dw) * 2.0)))

    def _motion_consistency(self, mem: _TrackMemory, raw: Point, dt: float | None) -> float:
        if mem.last_contact is None or dt is None:
            return 1.0
        predicted = (
            mem.last_contact[0] + mem.last_velocity[0] * dt,
            mem.last_contact[1] + mem.last_velocity[1] * dt,
        )
        err = hypot(raw[0] - predicted[0], raw[1] - predicted[1])
        return float(max(0.0, 1.0 - min(1.0, err / 0.08)))

    def _uncertainty(
        self,
        raw: Point,
        contact: Point,
        bbox_stability: float,
        motion_consistency: float,
        observed: bool,
    ) -> float:
        if not observed:
            return 1.0
        drift = hypot(raw[0] - contact[0], raw[1] - contact[1])
        return float(
            min(
                1.0,
                0.45 * (1.0 - bbox_stability)
                + 0.35 * (1.0 - motion_consistency)
                + 0.20 * min(1.0, drift / 0.04),
            )
        )
