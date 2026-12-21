"""Finite-line crossing verification that preserves existing geometry semantics.

Hysteresis and endpoint limits are not relaxed. Extra gates only reject unstable
or unconfirmed candidates and record diagnostic state.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.domain.spatial.line_tracker import LineCrossingTracker, LineCrossTransition
from app.domain.spatial.lines import LINE_HYSTERESIS, line_side, normalize_line_points
from app.domain.zones.geometry import Point

CrossingState = str


@dataclass
class CrossingVerification:
    state: CrossingState
    transition: LineCrossTransition | None
    rejection_reason: str | None
    point: Point
    prev_point: Point | None = None


class CrossingVerifier:
    def __init__(self, tracker: LineCrossingTracker | None = None) -> None:
        self.tracker = tracker or LineCrossingTracker()
        self._state: dict[tuple[str, int, str], str] = {}

    def update(
        self,
        *,
        camera_id: str,
        track_id: int,
        line_id: str,
        points: list[list[float]],
        point: Point,
        at: datetime,
        observed: bool,
        uncertainty: float = 0.0,
        observation_gap_sec: float = 0.0,
        identity_confidence: float = 1.0,
        predicted_only: bool = False,
        required_direction: str | None = None,
    ) -> CrossingVerification:
        key = (camera_id, track_id, line_id)
        a, b = normalize_line_points(points)
        side = line_side(point, a, b)
        extra_reason = None
        extra_state = None
        if predicted_only or not observed:
            extra_reason = "predicted_only"
            extra_state = "uncertain"
        elif observation_gap_sec > 2.5:
            extra_reason = "observation_gap_too_large"
            extra_state = "uncertain"
        elif identity_confidence < 0.45:
            extra_reason = "ambiguous_identity"
            extra_state = "uncertain"
        elif uncertainty >= 0.72 and abs(side) < LINE_HYSTERESIS * 2:
            extra_reason = "unstable_reference_point"
            extra_state = "within_crossing_band"
        if extra_reason is not None:
            # Freeze line-tracker state: do not confirm, and do not treat the
            # unstable/predicted sample as a new clear-side anchor.
            self.tracker.update(
                camera_id=camera_id,
                track_id=track_id,
                line_id=line_id,
                points=points,
                point=point,
                at=at,
                observed=False,
                required_direction=required_direction,
            )
            self._state[key] = extra_state or "uncertain"
            return CrossingVerification(extra_state or "uncertain", None, extra_reason, point)

        if abs(side) < LINE_HYSTERESIS:
            self._state[key] = "within_crossing_band"
        elif self._state.get(key) in {None, "stable_side"}:
            self._state[key] = "stable_side" if abs(side) >= LINE_HYSTERESIS else "approaching"
        else:
            self._state[key] = "approaching"

        cross = self.tracker.update(
            camera_id=camera_id,
            track_id=track_id,
            line_id=line_id,
            points=points,
            point=point,
            at=at,
            observed=observed,
            required_direction=required_direction,
        )
        if cross is not None:
            self._state[key] = "confirmed_crossing"
            return CrossingVerification("confirmed_crossing", cross, None, point, cross.prev_point)
        reason = None
        if self.tracker.last_rejections:
            raw = self.tracker.last_rejections[-1].rejection_reason
            reason = {
                "outside_segment": "outside_finite_segment",
                "insufficient_movement": "insufficient_observed_movement",
                "gap_too_large": "observation_gap_too_large",
                "unconfirmed_track": "predicted_only",
                "duplicate": "duplicate_occurrence",
                "init_on_line": "first_appearance_on_line",
                "no_side_flip": "incomplete_crossing",
            }.get(raw or "", raw)
            if reason in {"jitter", "incomplete_crossing", "first_appearance_on_line"}:
                self._state[key] = "rejected" if reason != "first_appearance_on_line" else "uncertain"
        return CrossingVerification(self._state.get(key, "stable_side"), None, reason, point)

    def clear_camera(self, camera_id: str) -> None:
        self.tracker.clear_camera(camera_id)
        self._state = {k: v for k, v in self._state.items() if k[0] != camera_id}
