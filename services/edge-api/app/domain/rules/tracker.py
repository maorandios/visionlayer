"""In-memory zone presence tracking with enter/exit/dwell transitions."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from math import hypot

# Vehicle classes often swap under YOLO/ByteTrack flicker — treat as compatible
# when coalescing fragmented track IDs.
_VEHICLE_CLASSES = frozenset({"car", "truck", "bus", "motorcycle", "bicycle"})


def _classes_compatible(a: str, b: str) -> bool:
    if a == b:
        return True
    return a in _VEHICLE_CLASSES and b in _VEHICLE_CLASSES


@dataclass(slots=True)
class PresenceState:
    entered_at: datetime
    last_seen_at: datetime
    object_class: str
    dwell_fired: bool = False
    # First time we observed outside while still considering the object "in".
    # Exit is deferred until continuous outside exceeds exit_hysteresis_sec —
    # suppresses zone_enter spam from bbox jitter at the polygon edge.
    outside_since: datetime | None = None
    last_point: tuple[float, float] | None = None


@dataclass(frozen=True, slots=True)
class ZoneTransition:
    kind: str  # zone_enter | zone_exit | zone_presence | dwell_threshold_reached
    zone_id: str
    duration_seconds: float
    entered_at: datetime
    occurrence_id: str


@dataclass(slots=True)
class _RecentLeave:
    track_id: int
    object_class: str
    left_at: datetime
    point: tuple[float, float] | None


class ZonePresenceTracker:
    """Tracks how long a track_id has continuously been inside a zone."""

    def __init__(
        self,
        *,
        exit_hysteresis_sec: float = 0.45,
        fragment_window_sec: float = 1.2,
        fragment_radius: float = 0.04,
        fragment_min_stale_sec: float = 0.3,
    ) -> None:
        self._states: dict[tuple[str, int, str], PresenceState] = {}
        # Recent confirmed leaves — used to absorb ByteTrack ID splits.
        self._recent_leaves: dict[tuple[str, str], list[_RecentLeave]] = {}
        # Seconds of continuous "outside" required before emitting zone_exit.
        self.exit_hysteresis_sec = max(0.0, float(exit_hysteresis_sec))
        # Coalesce a new track_id enter with a nearby *stale* / recent-leave presence.
        # Live neighbors (two people/cars both updating) must NOT be merged.
        self.fragment_window_sec = max(0.0, float(fragment_window_sec))
        self.fragment_radius = max(0.0, float(fragment_radius))
        self.fragment_min_stale_sec = max(0.0, float(fragment_min_stale_sec))

    def update(
        self,
        *,
        camera_id: str,
        track_id: int,
        zone_id: str,
        object_class: str,
        inside: bool,
        at: datetime,
        dwell_threshold_sec: float | None = None,
        point: tuple[float, float] | None = None,
    ) -> list[ZoneTransition]:
        """Update presence and return spatial transitions for this frame."""
        key = (camera_id, track_id, zone_id)
        events: list[ZoneTransition] = []

        if inside:
            existing = self._states.get(key)
            if existing is None:
                entered_at = at
                emit_enter = True
                donor_key = self._find_absorbable_presence(
                    camera_id=camera_id,
                    zone_id=zone_id,
                    track_id=track_id,
                    object_class=object_class,
                    point=point,
                    at=at,
                )
                if donor_key is not None:
                    donor = self._states.pop(donor_key)
                    entered_at = donor.entered_at
                    emit_enter = False
                elif self._matches_recent_leave(
                    camera_id=camera_id,
                    zone_id=zone_id,
                    object_class=object_class,
                    point=point,
                    at=at,
                ):
                    emit_enter = False

                state = PresenceState(
                    entered_at=entered_at,
                    last_seen_at=at,
                    object_class=object_class,
                    dwell_fired=False,
                    outside_since=None,
                    last_point=point,
                )
                self._states[key] = state
                if emit_enter:
                    occ = f"enter:{camera_id}:{track_id}:{zone_id}:{at.isoformat()}"
                    events.append(
                        ZoneTransition(
                            kind="zone_enter",
                            zone_id=zone_id,
                            duration_seconds=0.0,
                            entered_at=at,
                            occurrence_id=occ,
                        )
                    )
            else:
                # Came back inside before hysteresis elapsed — cancel pending exit.
                existing.last_seen_at = at
                existing.object_class = object_class
                existing.outside_since = None
                if point is not None:
                    existing.last_point = point

            state = self._states[key]
            duration = max(0.0, (at - state.entered_at).total_seconds())
            events.append(
                ZoneTransition(
                    kind="zone_presence",
                    zone_id=zone_id,
                    duration_seconds=duration,
                    entered_at=state.entered_at,
                    occurrence_id=f"presence:{camera_id}:{track_id}:{zone_id}",
                )
            )
            if (
                dwell_threshold_sec is not None
                and dwell_threshold_sec > 0
                and duration >= dwell_threshold_sec
                and not state.dwell_fired
            ):
                state.dwell_fired = True
                occ = (
                    f"dwell:{camera_id}:{track_id}:{zone_id}:"
                    f"{dwell_threshold_sec}:{state.entered_at.isoformat()}"
                )
                events.append(
                    ZoneTransition(
                        kind="dwell_threshold_reached",
                        zone_id=zone_id,
                        duration_seconds=duration,
                        entered_at=state.entered_at,
                        occurrence_id=occ,
                    )
                )
            return events

        # outside
        existing = self._states.get(key)
        if existing is None:
            return events

        if point is not None:
            existing.last_point = point

        if self.exit_hysteresis_sec <= 0:
            del self._states[key]
            self._record_leave(
                camera_id=camera_id,
                zone_id=zone_id,
                track_id=track_id,
                object_class=existing.object_class,
                left_at=at,
                point=existing.last_point,
            )
            duration = max(0.0, (at - existing.entered_at).total_seconds())
            occ = f"exit:{camera_id}:{track_id}:{zone_id}:{at.isoformat()}"
            events.append(
                ZoneTransition(
                    kind="zone_exit",
                    zone_id=zone_id,
                    duration_seconds=duration,
                    entered_at=existing.entered_at,
                    occurrence_id=occ,
                )
            )
            return events

        if existing.outside_since is None:
            existing.outside_since = at
            # Keep last_seen_at as last inside observation for dwell honesty.
            return events

        outside_for = (at - existing.outside_since).total_seconds()
        if outside_for < self.exit_hysteresis_sec:
            return events

        del self._states[key]
        # Exit timestamp = when continuous outside began (start of real leave).
        exit_at = existing.outside_since
        self._record_leave(
            camera_id=camera_id,
            zone_id=zone_id,
            track_id=track_id,
            object_class=existing.object_class,
            left_at=exit_at,
            point=existing.last_point,
        )
        duration = max(0.0, (exit_at - existing.entered_at).total_seconds())
        occ = f"exit:{camera_id}:{track_id}:{zone_id}:{exit_at.isoformat()}"
        events.append(
            ZoneTransition(
                kind="zone_exit",
                zone_id=zone_id,
                duration_seconds=duration,
                entered_at=existing.entered_at,
                occurrence_id=occ,
            )
        )
        return events

    def duration_seconds(
        self,
        *,
        camera_id: str,
        track_id: int,
        zone_id: str,
        at: datetime,
    ) -> float | None:
        state = self._states.get((camera_id, track_id, zone_id))
        if state is None:
            return None
        return max(0.0, (at - state.entered_at).total_seconds())

    def expire_stale(
        self,
        *,
        camera_id: str,
        now: datetime,
        max_gap_sec: float,
    ) -> list[tuple[int, str, ZoneTransition]]:
        """Close presences not refreshed for more than ``max_gap_sec``.

        Returns (track_id, object_class, zone_exit transition) tuples. The exit time is
        the last time the track was actually seen — not ``now`` — so dwell durations stay
        honest. ``max_gap_sec < 0`` flushes every presence for the camera.
        """
        closed: list[tuple[int, str, ZoneTransition]] = []
        for key in list(self._states.keys()):
            cam, track_id, zone_id = key
            if cam != camera_id:
                continue
            state = self._states[key]
            # Pending outside counts toward the gap from last inside observation.
            ref = state.last_seen_at
            gap = (now - ref).total_seconds()
            if max_gap_sec >= 0 and gap <= max_gap_sec:
                continue
            del self._states[key]
            at = state.outside_since or state.last_seen_at
            self._record_leave(
                camera_id=camera_id,
                zone_id=zone_id,
                track_id=track_id,
                object_class=state.object_class,
                left_at=at,
                point=state.last_point,
            )
            duration = max(0.0, (at - state.entered_at).total_seconds())
            closed.append(
                (
                    track_id,
                    state.object_class,
                    ZoneTransition(
                        kind="zone_exit",
                        zone_id=zone_id,
                        duration_seconds=duration,
                        entered_at=state.entered_at,
                        occurrence_id=f"exit:{camera_id}:{track_id}:{zone_id}:{at.isoformat()}",
                    ),
                )
            )
        return closed

    def flush_camera(self, camera_id: str, *, now: datetime) -> list[tuple[int, str, ZoneTransition]]:
        return self.expire_stale(camera_id=camera_id, now=now, max_gap_sec=-1.0)

    def clear(self) -> None:
        self._states.clear()
        self._recent_leaves.clear()

    def clear_camera(self, camera_id: str) -> None:
        self._states = {k: v for k, v in self._states.items() if k[0] != camera_id}
        self._recent_leaves = {k: v for k, v in self._recent_leaves.items() if k[0] != camera_id}

    def _point_near(
        self,
        a: tuple[float, float] | None,
        b: tuple[float, float] | None,
    ) -> bool:
        if a is None or b is None:
            # Without geometry, only time/class matching is available — refuse
            # proximity absorb so two real cars are not coalesced blindly.
            return False
        return hypot(a[0] - b[0], a[1] - b[1]) <= self.fragment_radius

    def _find_absorbable_presence(
        self,
        *,
        camera_id: str,
        zone_id: str,
        track_id: int,
        object_class: str,
        point: tuple[float, float] | None,
        at: datetime,
    ) -> tuple[str, int, str] | None:
        """Return key of a nearby *stale* same-zone presence to absorb (ID split).

        Donor must not have been refreshed for ``fragment_min_stale_sec`` — otherwise
        two live people/cars walking through the same zone get wrongly merged.
        """
        if self.fragment_window_sec <= 0 or self.fragment_radius <= 0:
            return None
        best_key: tuple[str, int, str] | None = None
        best_age = float("inf")
        for key, state in self._states.items():
            cam, tid, zid = key
            if cam != camera_id or zid != zone_id or tid == track_id:
                continue
            if not _classes_compatible(state.object_class, object_class):
                continue
            # Already walking out — a new nearby enter is a different object.
            if state.outside_since is not None:
                continue
            age = (at - state.last_seen_at).total_seconds()
            # Still receiving detections → a second real object, not a re-ID.
            if age < self.fragment_min_stale_sec:
                continue
            if age > self.fragment_window_sec:
                continue
            if not self._point_near(point, state.last_point):
                continue
            if age < best_age:
                best_age = age
                best_key = key
        return best_key

    def _matches_recent_leave(
        self,
        *,
        camera_id: str,
        zone_id: str,
        object_class: str,
        point: tuple[float, float] | None,
        at: datetime,
    ) -> bool:
        if self.fragment_window_sec <= 0:
            return False
        bucket = self._recent_leaves.get((camera_id, zone_id))
        if not bucket:
            return False
        # Drop expired leaves; consume the first spatial match so one leave
        # absorbs at most one fragmented re-enter.
        kept: list[_RecentLeave] = []
        matched = False
        for leave in bucket:
            age = (at - leave.left_at).total_seconds()
            if age > self.fragment_window_sec:
                continue
            if (
                not matched
                and _classes_compatible(leave.object_class, object_class)
                and self._point_near(point, leave.point)
            ):
                matched = True
                continue  # consume this leave
            kept.append(leave)
        if kept:
            self._recent_leaves[(camera_id, zone_id)] = kept
        else:
            self._recent_leaves.pop((camera_id, zone_id), None)
        return matched

    def _record_leave(
        self,
        *,
        camera_id: str,
        zone_id: str,
        track_id: int,
        object_class: str,
        left_at: datetime,
        point: tuple[float, float] | None,
    ) -> None:
        if self.fragment_window_sec <= 0:
            return
        key = (camera_id, zone_id)
        bucket = self._recent_leaves.setdefault(key, [])
        bucket.append(
            _RecentLeave(
                track_id=track_id,
                object_class=object_class,
                left_at=left_at,
                point=point,
            )
        )
        # Bound memory — keep only leaves that could still match.
        cutoff_age = self.fragment_window_sec
        self._recent_leaves[key] = [
            leave
            for leave in bucket
            if (left_at - leave.left_at).total_seconds() <= cutoff_age
        ]
