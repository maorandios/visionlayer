"""Configurable object/scene indexing selection policies."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.domain.semantic import (
    DEFAULT_MIN_CROP_AREA_PX,
    DEFAULT_MIN_OBJECT_CONF,
    DEFAULT_TRACK_REFRESH_SEC,
)


@dataclass
class TrackObservationState:
    track_id: int
    class_name: str
    last_embed_ts_ms: int
    best_area: int
    best_conf: float
    embed_count: int = 0


@dataclass
class EfficientObjectGate:
    """Decide whether to embed/store an object observation under efficient policy."""

    refresh_sec: float = DEFAULT_TRACK_REFRESH_SEC
    min_conf: float = DEFAULT_MIN_OBJECT_CONF
    min_area_px: int = DEFAULT_MIN_CROP_AREA_PX
    # Allow small crops when confidence is high (distant but clear objects).
    small_crop_conf: float = 0.75
    quality_improve_ratio: float = 1.35
    _tracks: dict[int, TrackObservationState] = field(default_factory=dict)

    def should_index(
        self,
        *,
        track_id: int | None,
        class_name: str,
        confidence: float,
        crop_area: int,
        timestamp_ms: int,
        policy: str,
    ) -> tuple[bool, str]:
        if policy == "baseline":
            return True, "baseline_all"

        if confidence < self.min_conf:
            return False, "low_confidence"
        if crop_area < self.min_area_px and confidence < self.small_crop_conf:
            return False, "small_low_quality"

        if track_id is None:
            # No tracker — still apply quality filter only.
            return True, "quality_ok_no_track"

        state = self._tracks.get(int(track_id))
        if state is None:
            self._tracks[int(track_id)] = TrackObservationState(
                track_id=int(track_id),
                class_name=class_name,
                last_embed_ts_ms=timestamp_ms,
                best_area=crop_area,
                best_conf=confidence,
                embed_count=1,
            )
            return True, "first_track_obs"

        refresh_ms = int(max(0.5, self.refresh_sec) * 1000.0)
        due_refresh = (timestamp_ms - state.last_embed_ts_ms) >= refresh_ms
        improved = (
            crop_area >= int(state.best_area * self.quality_improve_ratio)
            or confidence >= state.best_conf + 0.12
        )
        if due_refresh or improved:
            state.last_embed_ts_ms = timestamp_ms
            state.best_area = max(state.best_area, crop_area)
            state.best_conf = max(state.best_conf, confidence)
            state.embed_count += 1
            return True, "refresh" if due_refresh else "quality_improve"
        return False, "track_redundant"


def compact_hsv_scores(scores: dict[str, float]) -> dict[str, float]:
    """Store only meaningful HSV soft scores (compact payload)."""
    out: dict[str, float] = {}
    for k, v in scores.items():
        fv = float(v)
        if fv >= 0.02:
            out[str(k)] = round(fv, 4)
    if not out:
        out["unknown"] = 1.0
    return out


def scene_change_score(prev_gray: Any, curr_bgr: Any) -> float:
    """Lightweight mean abs diff on downscaled grayscale (0..1). No embedding."""
    import cv2
    import numpy as np

    if prev_gray is None or curr_bgr is None:
        return 1.0
    gray = cv2.cvtColor(curr_bgr, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, (64, 36), interpolation=cv2.INTER_AREA)
    if prev_gray.shape != small.shape:
        return 1.0
    diff = np.mean(np.abs(small.astype(np.float32) - prev_gray.astype(np.float32))) / 255.0
    return float(diff)


def downscale_gray(image_bgr: Any) -> Any:
    import cv2

    gray = cv2.cvtColor(image_bgr, cv2.COLOR_BGR2GRAY)
    return cv2.resize(gray, (64, 36), interpolation=cv2.INTER_AREA)
