"""Shared track record for candidate engines."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from trackers.bytetrack_core import xyah_to_xyxy


@dataclass
class CandidateTrack:
    track_id: int
    class_name: str
    mean: np.ndarray
    covariance: np.ndarray
    score: float
    hits: int = 1
    age: int = 1
    time_since_update: int = 0
    state: str = "tracked"
    start_frame: int = 0
    frames_seen: int = 1
    last_timestamp: float | None = None
    first_timestamp: float | None = None
    last_observation: np.ndarray | None = None
    prev_observation: np.ndarray | None = None
    velocity: np.ndarray = field(default_factory=lambda: np.zeros(2, dtype=np.float32))
    appearance: np.ndarray | None = None
    history: list[tuple[float, float, float]] = field(default_factory=list)

    @property
    def tlbr(self) -> np.ndarray:
        return xyah_to_xyxy(self.mean[:4])
