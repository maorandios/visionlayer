"""In-memory zone presence tracking with enter/exit/dwell transitions."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from math import hypot

# Vehicle classes often swap under YOLO/ByteTrack flicker — treat as compatible
# when coalescing fragmented track IDs.
_VEHICLE_CLASSES = frozenset({"car", "truck", "bus", "motorcycle", "bicycle"})


def _classes_compatible(a: str, b: str) -> bool:
    if a == b:
        return True
    return a in _VEHICLE_CLASSES and b in _VEHICLE_CLASSES


def _as_bbox(
    bbox: tuple[float, float, float, float] | list[float] | None,
) -> tuple[float, float, float, float] | None:
    if bbox is None or len(bbox) < 4:
        return None
    return (float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))


def _bbox_iou(
    a: tuple[float, float, float, float] | None,
    b: tuple[float, float, float, float] | None,
) -> float:
    if a is None or b is None:
        return 0.0
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    denom = area_a + area_b - inter
    return inter / denom if denom > 0 else 0.0


def _boxes_same_vehicle(
    bbox: tuple[float, float, float, float] | None,
    last_bbox: tuple[float, float, float, float] | None,
    point: tuple[float, float] | None,
    last_point: tuple[float, float] | None,
) -> bool:
    """True when two detections are the same vehicle, including split/headlight boxes."""
    iou = _bbox_iou(bbox, last_bbox)
    iomin = _bbox_iomin(bbox, last_bbox)
    if iou >= 0.15 or iomin >= 0.30:
        return True
    # A split detection can sit beside the main box: little IoU, but the boxes
    # still touch and their centers stay within one vehicle length.
    if bbox is not None and last_bbox is not None and iou > 0.0:
        ax1, ay1, ax2, ay2 = bbox
        bx1, by1, bx2, by2 = last_bbox
        center_dist = hypot((ax1 + ax2) / 2.0 - (bx1 + bx2) / 2.0, (ay1 + ay2) / 2.0 - (by1 + by2) / 2.0)
        diag = max(hypot(ax2 - ax1, ay2 - ay1), hypot(bx2 - bx1, by2 - by1), 1.0)
        if center_dist <= 0.70 * diag:
            return True
    if point is None or last_point is None:
        return False
    dist = hypot(point[0] - last_point[0], point[1] - last_point[1])
    if dist <= 0.045:
        return True
    # Night glare often splits one car into two modestly overlapping boxes.
    return (iou >= 0.10 or iomin >= 0.25) and dist <= 0.09


def _recent_bbox_tuple(
    recent: list[tuple[datetime, tuple[float, float, float, float]]] | tuple[tuple[float, float, float, float], ...],
) -> tuple[tuple[float, float, float, float], ...]:
    boxes: list[tuple[float, float, float, float]] = []
    for item in recent:
        if isinstance(item, tuple) and len(item) == 2 and isinstance(item[1], tuple):
            boxes.append(item[1])
        elif isinstance(item, tuple) and len(item) == 4:
            boxes.append(item)  # type: ignore[arg-type]
    return tuple(boxes)


def _matches_vehicle_boxes(
    bbox: tuple[float, float, float, float] | None,
    point: tuple[float, float] | None,
    last_bbox: tuple[float, float, float, float] | None,
    last_point: tuple[float, float] | None,
    recent_bboxes: tuple[tuple[float, float, float, float], ...] = (),
) -> bool:
    if _boxes_same_vehicle(bbox, last_bbox, point, last_point):
        return True
    for prev in recent_bboxes:
        if prev != last_bbox and _boxes_same_vehicle(bbox, prev, point, last_point):
            return True
    return False


def _bbox_iomin(
    a: tuple[float, float, float, float] | None,
    b: tuple[float, float, float, float] | None,
) -> float:
    if a is None or b is None:
        return 0.0
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    area_b = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    smaller = min(area_a, area_b)
    return inter / smaller if smaller > 0 else 0.0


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
    prev_point: tuple[float, float] | None = None
    prev_seen_at: datetime | None = None
    last_bbox: tuple[float, float, float, float] | None = None
    # Recent boxes for this stay. A split ID can replace last_bbox with a fragment;
    # later full boxes still need to match the earlier complete detection.
    recent_bboxes: list[tuple[datetime, tuple[float, float, float, float]]] = field(default_factory=list)
    # True when the object was observed outside before this inside session.
    crossed_boundary: bool = False
    membership: str = "inside"  # outside|entering|inside|exiting|temporarily_unobserved|unknown


@dataclass(frozen=True, slots=True)
class ZoneTransition:
    kind: str  # zone_enter | appeared_inside | zone_exit | zone_presence | dwell | track_lost
    zone_id: str
    duration_seconds: float
    entered_at: datetime
    occurrence_id: str
    membership: str | None = None
    reason: str | None = None


@dataclass(slots=True)
class _RecentLeave:
    track_id: int
    object_class: str
    left_at: datetime
    last_seen_at: datetime
    point: tuple[float, float] | None
    prev_point: tuple[float, float] | None
    prev_seen_at: datetime | None
    last_bbox: tuple[float, float, float, float] | None
    recent_bboxes: tuple[tuple[float, float, float, float], ...] = ()


@dataclass(slots=True)
class _RecentOutside:
    track_id: int
    object_class: str
    seen_at: datetime
    point: tuple[float, float] | None
    consumed: bool = False


@dataclass(slots=True)
class _LostInside:
    track_id: int
    object_class: str
    lost_at: datetime
    entered_at: datetime
    last_seen_at: datetime
    point: tuple[float, float] | None
    prev_point: tuple[float, float] | None
    prev_seen_at: datetime | None
    last_bbox: tuple[float, float, float, float] | None
    crossed_boundary: bool
    dwell_fired: bool
    recent_bboxes: tuple[tuple[float, float, float, float], ...] = ()


class ZonePresenceTracker:
    """Tracks how long a track_id has continuously been inside a zone."""

    def __init__(
        self,
        *,
        exit_hysteresis_sec: float = 0.45,
        fragment_window_sec: float = 1.2,
        fragment_radius: float = 0.04,
        fragment_min_stale_sec: float = 0.3,
        late_entry_bootstrap_sec: float = 1.0,
        outside_handoff_sec: float = 2.0,
        lost_absorb_sec: float = 12.0,
        session_absorb_sec: float = 12.0,
        session_absorb_radius: float = 0.08,
    ) -> None:
        self._states: dict[tuple[str, int, str], PresenceState] = {}
        # Recent confirmed leaves — used to absorb ByteTrack ID splits.
        self._recent_leaves: dict[tuple[str, str], list[_RecentLeave]] = {}
        # Tracks observed outside a zone (enables true outside→inside enter).
        self._outside_seen: set[tuple[str, int, str]] = set()
        # Unmatched outside observations, used when ByteTrack swaps IDs at the boundary.
        self._recent_outside: dict[tuple[str, str], list[_RecentOutside]] = {}
        # Tracks lost while still inside — absorb a nearby reacquire without a second enter.
        self._lost_inside: dict[tuple[str, str], list[_LostInside]] = {}
        # First observation time per camera. During bootstrap, first-seen-inside stays
        # appeared_inside so reconnect / clip start does not invent entries.
        self._camera_started_at: dict[str, datetime] = {}
        # Extra live IDs for the same vehicle stay mapped onto the canonical track.
        self._aliases: dict[tuple[str, int, str], int] = {}
        # Seconds of continuous "outside" required before emitting zone_exit.
        self.exit_hysteresis_sec = max(0.0, float(exit_hysteresis_sec))
        # Coalesce a new track_id enter with a nearby *stale* / recent-leave presence.
        # Live neighbors (two people/cars both updating) must NOT be merged.
        self.fragment_window_sec = max(0.0, float(fragment_window_sec))
        self.fragment_radius = max(0.0, float(fragment_radius))
        self.fragment_min_stale_sec = max(0.0, float(fragment_min_stale_sec))
        self.late_entry_bootstrap_sec = max(0.0, float(late_entry_bootstrap_sec))
        self.outside_handoff_sec = max(0.0, float(outside_handoff_sec))
        self.lost_absorb_sec = max(0.0, float(lost_absorb_sec))
        # Same physical object can lose its track for several seconds (small/distant
        # vehicles). Keep the inside session absorbable across that gap.
        self.session_absorb_sec = max(0.0, float(session_absorb_sec))
        self.session_absorb_radius = max(0.0, float(session_absorb_radius))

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
        bbox: tuple[float, float, float, float] | list[float] | None = None,
    ) -> list[ZoneTransition]:
        """Update presence and return spatial transitions for this frame."""
        raw_track_id = track_id
        track_id = self._canonical_track_id(camera_id, track_id, zone_id)
        key = (camera_id, track_id, zone_id)
        events: list[ZoneTransition] = []
        self._camera_started_at.setdefault(camera_id, at)
        box = _as_bbox(bbox)

        if inside:
            existing = self._states.get(key)
            if existing is None and raw_track_id != track_id:
                self._aliases.pop((camera_id, raw_track_id, zone_id), None)
                track_id = raw_track_id
                key = (camera_id, track_id, zone_id)
            if existing is None:
                live_key = self._find_live_duplicate(
                    camera_id=camera_id,
                    zone_id=zone_id,
                    track_id=track_id,
                    object_class=object_class,
                    point=point,
                    bbox=box,
                    at=at,
                )
                if live_key is not None:
                    # Same vehicle already tracked under another live ID.
                    self._aliases[(camera_id, raw_track_id, zone_id)] = live_key[1]
                    track_id = live_key[1]
                    key = live_key
                    existing = self._states.get(key)
            if existing is None:
                entered_at = at
                # Default: first observation inside is NOT a boundary crossing.
                emit_enter = False
                emit_appeared = True
                crossed = False
                enter_reason = "outside_to_inside"
                dwell_fired = False
                carried_boxes: list[tuple[datetime, tuple[float, float, float, float]]] = []
                donor_key = self._find_absorbable_presence(
                    camera_id=camera_id,
                    zone_id=zone_id,
                    track_id=track_id,
                    object_class=object_class,
                    point=point,
                    bbox=box,
                    at=at,
                )
                lost = None if donor_key is not None else self._find_absorbable_lost(
                    camera_id=camera_id,
                    zone_id=zone_id,
                    track_id=track_id,
                    object_class=object_class,
                    point=point,
                    bbox=box,
                    at=at,
                )
                if donor_key is not None:
                    donor = self._states.pop(donor_key)
                    self._retarget_aliases(
                        camera_id=camera_id,
                        zone_id=zone_id,
                        old_track_id=donor_key[1],
                        new_track_id=track_id,
                    )
                    entered_at = donor.entered_at
                    emit_appeared = False
                    crossed = donor.crossed_boundary
                    dwell_fired = donor.dwell_fired
                    carried_boxes = list(donor.recent_bboxes)
                    self._consume_outside_record(
                        camera_id=camera_id,
                        zone_id=zone_id,
                        track_id=track_id,
                        object_class=object_class,
                        at=at,
                    )
                elif lost is not None:
                    self._retarget_aliases(
                        camera_id=camera_id,
                        zone_id=zone_id,
                        old_track_id=lost.track_id,
                        new_track_id=track_id,
                    )
                    entered_at = lost.entered_at
                    emit_appeared = False
                    crossed = lost.crossed_boundary
                    dwell_fired = lost.dwell_fired
                    carried_boxes = [(lost.last_seen_at, box_item) for box_item in lost.recent_bboxes]
                    self._consume_outside_record(
                        camera_id=camera_id,
                        zone_id=zone_id,
                        track_id=track_id,
                        object_class=object_class,
                        at=at,
                    )
                elif self._matches_recent_leave(
                    camera_id=camera_id,
                    zone_id=zone_id,
                    object_class=object_class,
                    point=point,
                    bbox=box,
                    at=at,
                ):
                    # Fragment re-acquire after leave — treat as continued presence.
                    emit_appeared = False
                    crossed = True
                elif self._had_outside_observation(
                    camera_id=camera_id,
                    track_id=track_id,
                    zone_id=zone_id,
                ):
                    # Confirmed outside → inside = physical enter.
                    emit_enter = True
                    emit_appeared = False
                    crossed = True
                    enter_reason = "outside_to_inside"
                    self._consume_outside_record(
                        camera_id=camera_id,
                        zone_id=zone_id,
                        track_id=track_id,
                        object_class=object_class,
                        at=at,
                    )
                elif self._consume_outside_handoff(
                    camera_id=camera_id,
                    zone_id=zone_id,
                    track_id=track_id,
                    object_class=object_class,
                    at=at,
                ):
                    # Same object likely reacquired under a new ID after being seen outside.
                    emit_enter = True
                    emit_appeared = False
                    crossed = True
                    enter_reason = "outside_handoff"
                elif self._late_entry_allowed(camera_id=camera_id, at=at):
                    # Track was born already inside after the scene was bootstrapped.
                    # Multi-object entries often miss the outside frames (occlusion / late ID).
                    emit_enter = True
                    emit_appeared = False
                    crossed = True
                    enter_reason = "late_detected_entry"

                state = PresenceState(
                    entered_at=entered_at,
                    last_seen_at=at,
                    object_class=object_class,
                    dwell_fired=dwell_fired,
                    outside_since=None,
                    last_point=point,
                    last_bbox=box,
                    recent_bboxes=(
                        carried_boxes + ([(at, box)] if box is not None else [])
                    )[-12:],
                    crossed_boundary=crossed,
                    membership="inside" if not emit_enter else "entering",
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
                            membership="entering",
                            reason=enter_reason,
                        )
                    )
                elif emit_appeared:
                    occ = f"appeared:{camera_id}:{track_id}:{zone_id}:{at.isoformat()}"
                    events.append(
                        ZoneTransition(
                            kind="appeared_inside",
                            zone_id=zone_id,
                            duration_seconds=0.0,
                            entered_at=at,
                            occurrence_id=occ,
                            membership="inside",
                            reason="first_observation_inside",
                        )
                    )
            else:
                # Came back inside before hysteresis elapsed — cancel pending exit.
                self._refresh_presence(
                    existing,
                    object_class=object_class,
                    at=at,
                    point=point,
                    bbox=box,
                )
                existing.outside_since = None
                existing.membership = "inside"

            state = self._states[key]
            duration = max(0.0, (at - state.entered_at).total_seconds())
            # Presence alerts remain eligible for appeared_inside sessions.
            events.append(
                ZoneTransition(
                    kind="zone_presence",
                    zone_id=zone_id,
                    duration_seconds=duration,
                    entered_at=state.entered_at,
                    occurrence_id=f"presence:{camera_id}:{track_id}:{zone_id}",
                    membership="inside",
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
        self._outside_seen.add((camera_id, track_id, zone_id))
        self._record_outside(
            camera_id=camera_id,
            zone_id=zone_id,
            track_id=track_id,
            object_class=object_class,
            at=at,
            point=point,
        )
        existing = self._states.get(key)
        if existing is None:
            return events

        if point is not None:
            existing.last_point = point
        existing.membership = "exiting"

        if self.exit_hysteresis_sec <= 0:
            del self._states[key]
            self._drop_aliases(camera_id=camera_id, zone_id=zone_id, track_id=track_id)
            self._record_leave(
                camera_id=camera_id,
                zone_id=zone_id,
                track_id=track_id,
                object_class=existing.object_class,
                left_at=at,
                last_seen_at=existing.last_seen_at,
                point=existing.last_point,
                prev_point=existing.prev_point,
                prev_seen_at=existing.prev_seen_at,
                last_bbox=existing.last_bbox,
                recent_bboxes=_recent_bbox_tuple(existing.recent_bboxes),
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
        self._drop_aliases(camera_id=camera_id, zone_id=zone_id, track_id=track_id)
        # Exit timestamp = when continuous outside began (start of real leave).
        exit_at = existing.outside_since
        self._record_leave(
            camera_id=camera_id,
            zone_id=zone_id,
            track_id=track_id,
            object_class=existing.object_class,
            left_at=exit_at,
            last_seen_at=existing.last_seen_at,
            point=existing.last_point,
            prev_point=existing.prev_point,
            prev_seen_at=existing.prev_seen_at,
            last_bbox=existing.last_bbox,
            recent_bboxes=_recent_bbox_tuple(existing.recent_bboxes),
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
        track_id = self._canonical_track_id(camera_id, track_id, zone_id)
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

        Tracking loss without a confirmed outside observation emits ``track_lost``
        (not ``zone_exit``). Pending exit hysteresis that already observed outside
        still completes as ``zone_exit``. ``max_gap_sec < 0`` flushes the camera.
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
            self._drop_aliases(camera_id=camera_id, zone_id=zone_id, track_id=track_id)
            at = state.outside_since or state.last_seen_at
            duration = max(0.0, (at - state.entered_at).total_seconds())
            if state.outside_since is not None:
                self._record_leave(
                    camera_id=camera_id,
                    zone_id=zone_id,
                    track_id=track_id,
                    object_class=state.object_class,
                    left_at=at,
                    last_seen_at=state.last_seen_at,
                    point=state.last_point,
                    prev_point=state.prev_point,
                    prev_seen_at=state.prev_seen_at,
                    last_bbox=state.last_bbox,
                    recent_bboxes=_recent_bbox_tuple(state.recent_bboxes),
                )
                kind = "zone_exit"
                occ = f"exit:{camera_id}:{track_id}:{zone_id}:{at.isoformat()}"
                membership = "outside"
            else:
                kind = "track_lost"
                occ = f"lost:{camera_id}:{track_id}:{zone_id}:{at.isoformat()}"
                membership = "temporarily_unobserved"
                self._record_lost_inside(
                    camera_id=camera_id,
                    zone_id=zone_id,
                    track_id=track_id,
                    object_class=state.object_class,
                    lost_at=now,
                    entered_at=state.entered_at,
                    last_seen_at=state.last_seen_at,
                    point=state.last_point,
                    prev_point=state.prev_point,
                    prev_seen_at=state.prev_seen_at,
                    last_bbox=state.last_bbox,
                    crossed_boundary=state.crossed_boundary,
                    dwell_fired=state.dwell_fired,
                    recent_bboxes=_recent_bbox_tuple(state.recent_bboxes),
                )
            closed.append(
                (
                    track_id,
                    state.object_class,
                    ZoneTransition(
                        kind=kind,
                        zone_id=zone_id,
                        duration_seconds=duration,
                        entered_at=state.entered_at,
                        occurrence_id=occ,
                        membership=membership,
                    ),
                )
            )
        return closed

    def flush_camera(self, camera_id: str, *, now: datetime) -> list[tuple[int, str, ZoneTransition]]:
        return self.expire_stale(camera_id=camera_id, now=now, max_gap_sec=-1.0)

    def clear(self) -> None:
        self._states.clear()
        self._recent_leaves.clear()
        self._outside_seen.clear()
        self._recent_outside.clear()
        self._lost_inside.clear()
        self._camera_started_at.clear()
        self._aliases.clear()

    def clear_camera(self, camera_id: str) -> None:
        self._states = {k: v for k, v in self._states.items() if k[0] != camera_id}
        self._recent_leaves = {k: v for k, v in self._recent_leaves.items() if k[0] != camera_id}
        self._outside_seen = {k for k in self._outside_seen if k[0] != camera_id}
        self._recent_outside = {k: v for k, v in self._recent_outside.items() if k[0] != camera_id}
        self._lost_inside = {k: v for k, v in self._lost_inside.items() if k[0] != camera_id}
        self._camera_started_at.pop(camera_id, None)
        self._aliases = {k: v for k, v in self._aliases.items() if k[0] != camera_id}

    def _canonical_track_id(self, camera_id: str, track_id: int, zone_id: str) -> int:
        seen: set[int] = set()
        current = int(track_id)
        while current not in seen:
            seen.add(current)
            nxt = self._aliases.get((camera_id, current, zone_id))
            if nxt is None:
                return current
            current = int(nxt)
        return int(track_id)

    def _drop_aliases(self, *, camera_id: str, zone_id: str, track_id: int) -> None:
        self._aliases = {
            key: canon
            for key, canon in self._aliases.items()
            if not (key[0] == camera_id and key[2] == zone_id and (key[1] == track_id or canon == track_id))
        }

    def _retarget_aliases(
        self,
        *,
        camera_id: str,
        zone_id: str,
        old_track_id: int,
        new_track_id: int,
    ) -> None:
        if old_track_id == new_track_id:
            return
        updated: dict[tuple[str, int, str], int] = {}
        for key, canon in self._aliases.items():
            cam, tid, zid = key
            if cam == camera_id and zid == zone_id and canon == old_track_id:
                updated[key] = new_track_id
            else:
                updated[key] = canon
        self._aliases = updated

    def _had_outside_observation(self, *, camera_id: str, track_id: int, zone_id: str) -> bool:
        return (camera_id, track_id, zone_id) in self._outside_seen

    def _late_entry_allowed(self, *, camera_id: str, at: datetime) -> bool:
        started = self._camera_started_at.get(camera_id)
        if started is None:
            return False
        return (at - started).total_seconds() >= self.late_entry_bootstrap_sec

    def _record_outside(
        self,
        *,
        camera_id: str,
        zone_id: str,
        track_id: int,
        object_class: str,
        at: datetime,
        point: tuple[float, float] | None,
    ) -> None:
        if self.outside_handoff_sec <= 0:
            return
        key = (camera_id, zone_id)
        bucket = [
            item
            for item in self._recent_outside.get(key, [])
            if (at - item.seen_at).total_seconds() <= self.outside_handoff_sec
            and item.track_id != track_id
        ]
        bucket.append(
            _RecentOutside(
                track_id=track_id,
                object_class=object_class,
                seen_at=at,
                point=point,
            )
        )
        self._recent_outside[key] = bucket

    def _consume_outside_record(
        self,
        *,
        camera_id: str,
        zone_id: str,
        track_id: int,
        object_class: str,
        at: datetime,
    ) -> bool:
        key = (camera_id, zone_id)
        bucket = self._recent_outside.get(key)
        if not bucket:
            return False
        kept: list[_RecentOutside] = []
        consumed = False
        for item in bucket:
            age = (at - item.seen_at).total_seconds()
            if age > self.outside_handoff_sec:
                continue
            if (
                not consumed
                and item.track_id == track_id
                and _classes_compatible(item.object_class, object_class)
            ):
                consumed = True
                continue
            kept.append(item)
        if kept:
            self._recent_outside[key] = kept
        else:
            self._recent_outside.pop(key, None)
        return consumed

    def _consume_outside_handoff(
        self,
        *,
        camera_id: str,
        zone_id: str,
        track_id: int,
        object_class: str,
        at: datetime,
    ) -> bool:
        if self.outside_handoff_sec <= 0:
            return False
        key = (camera_id, zone_id)
        bucket = self._recent_outside.get(key)
        if not bucket:
            return False
        kept: list[_RecentOutside] = []
        consumed = False
        for item in bucket:
            age = (at - item.seen_at).total_seconds()
            if age > self.outside_handoff_sec:
                continue
            if item.consumed:
                continue
            if (
                not consumed
                and item.track_id != track_id
                and _classes_compatible(item.object_class, object_class)
            ):
                consumed = True
                continue
            kept.append(item)
        if kept:
            self._recent_outside[key] = kept
        else:
            self._recent_outside.pop(key, None)
        return consumed

    def _record_lost_inside(
        self,
        *,
        camera_id: str,
        zone_id: str,
        track_id: int,
        object_class: str,
        lost_at: datetime,
        entered_at: datetime,
        last_seen_at: datetime,
        point: tuple[float, float] | None,
        prev_point: tuple[float, float] | None,
        prev_seen_at: datetime | None,
        last_bbox: tuple[float, float, float, float] | None,
        crossed_boundary: bool,
        dwell_fired: bool,
        recent_bboxes: tuple[tuple[float, float, float, float], ...] = (),
    ) -> None:
        if self.lost_absorb_sec <= 0:
            return
        key = (camera_id, zone_id)
        bucket = [
            item
            for item in self._lost_inside.get(key, [])
            if (lost_at - item.lost_at).total_seconds() <= self.lost_absorb_sec
        ]
        bucket.append(
            _LostInside(
                track_id=track_id,
                object_class=object_class,
                lost_at=lost_at,
                entered_at=entered_at,
                last_seen_at=last_seen_at,
                point=point,
                prev_point=prev_point,
                prev_seen_at=prev_seen_at,
                last_bbox=last_bbox,
                crossed_boundary=crossed_boundary,
                dwell_fired=dwell_fired,
                recent_bboxes=recent_bboxes,
            )
        )
        self._lost_inside[key] = bucket

    def _find_absorbable_lost(
        self,
        *,
        camera_id: str,
        zone_id: str,
        track_id: int,
        object_class: str,
        point: tuple[float, float] | None,
        bbox: tuple[float, float, float, float] | None,
        at: datetime,
    ) -> _LostInside | None:
        if self.lost_absorb_sec <= 0:
            return None
        key = (camera_id, zone_id)
        bucket = self._lost_inside.get(key)
        if not bucket:
            return None
        kept: list[_LostInside] = []
        matched: _LostInside | None = None
        for item in bucket:
            age = (at - item.lost_at).total_seconds()
            if age > self.lost_absorb_sec:
                continue
            if (
                matched is None
                and _classes_compatible(item.object_class, object_class)
                and self._continues_session(
                    object_class=object_class,
                    other_class=item.object_class,
                    point=point,
                    bbox=bbox,
                    last_point=item.point,
                    prev_point=item.prev_point,
                    last_seen_at=item.last_seen_at,
                    prev_seen_at=item.prev_seen_at,
                    last_bbox=item.last_bbox,
                    at=at,
                    live=False,
                    recent_bboxes=item.recent_bboxes,
                )
            ):
                matched = item
                continue
            kept.append(item)
        if kept:
            self._lost_inside[key] = kept
        else:
            self._lost_inside.pop(key, None)
        return matched

    def _refresh_presence(
        self,
        state: PresenceState,
        *,
        object_class: str,
        at: datetime,
        point: tuple[float, float] | None,
        bbox: tuple[float, float, float, float] | None,
    ) -> None:
        if point is not None:
            if state.last_point is not None and state.last_seen_at != at:
                state.prev_point = state.last_point
                state.prev_seen_at = state.last_seen_at
            state.last_point = point
        if bbox is not None:
            state.last_bbox = bbox
            state.recent_bboxes.append((at, bbox))
            cutoff = at.timestamp() - 2.5
            state.recent_bboxes = [
                item for item in state.recent_bboxes if item[0].timestamp() >= cutoff
            ][-12:]
        state.last_seen_at = at
        state.object_class = object_class

    def _predict_point(
        self,
        *,
        last_point: tuple[float, float] | None,
        prev_point: tuple[float, float] | None,
        last_seen_at: datetime,
        prev_seen_at: datetime | None,
        at: datetime,
    ) -> tuple[float, float] | None:
        if last_point is None:
            return None
        if prev_point is None or prev_seen_at is None:
            return last_point
        dt = (last_seen_at - prev_seen_at).total_seconds()
        age = (at - last_seen_at).total_seconds()
        if dt <= 0.04 or age < 0:
            return last_point
        vx = (last_point[0] - prev_point[0]) / dt
        vy = (last_point[1] - prev_point[1]) / dt
        speed = hypot(vx, vy)
        if speed > 0.40:
            vx *= 0.40 / speed
            vy *= 0.40 / speed
        return (last_point[0] + vx * age, last_point[1] + vy * age)

    def _continues_session(
        self,
        *,
        object_class: str,
        other_class: str,
        point: tuple[float, float] | None,
        bbox: tuple[float, float, float, float] | None,
        last_point: tuple[float, float] | None,
        prev_point: tuple[float, float] | None,
        last_seen_at: datetime,
        prev_seen_at: datetime | None,
        last_bbox: tuple[float, float, float, float] | None,
        at: datetime,
        live: bool,
        recent_bboxes: tuple[tuple[float, float, float, float], ...] = (),
    ) -> bool:
        vehicles = object_class in _VEHICLE_CLASSES and other_class in _VEHICLE_CLASSES
        if vehicles and _matches_vehicle_boxes(
            bbox,
            point,
            last_bbox,
            last_point,
            recent_bboxes,
        ):
            return True
        if live:
            return False
        if point is None or last_point is None:
            return False
        age = max(0.0, (at - last_seen_at).total_seconds())
        radius = self._absorb_radius(object_class, other_class)
        if vehicles:
            if prev_point is None:
                radius = max(radius, min(0.22, 0.10 + 0.14 * age))
            else:
                radius = max(radius, 0.10)
        if hypot(point[0] - last_point[0], point[1] - last_point[1]) <= radius:
            return True
        predicted = self._predict_point(
            last_point=last_point,
            prev_point=prev_point,
            last_seen_at=last_seen_at,
            prev_seen_at=prev_seen_at,
            at=at,
        )
        if predicted is None:
            return False
        return hypot(point[0] - predicted[0], point[1] - predicted[1]) <= max(radius, 0.10)

    def _find_live_duplicate(
        self,
        *,
        camera_id: str,
        zone_id: str,
        track_id: int,
        object_class: str,
        point: tuple[float, float] | None,
        bbox: tuple[float, float, float, float] | None,
        at: datetime,
    ) -> tuple[str, int, str] | None:
        if object_class not in _VEHICLE_CLASSES or bbox is None:
            return None
        best_key: tuple[str, int, str] | None = None
        best_score = -1.0
        for key, state in self._states.items():
            cam, tid, zid = key
            if cam != camera_id or zid != zone_id or tid == track_id:
                continue
            if state.object_class not in _VEHICLE_CLASSES:
                continue
            age = (at - state.last_seen_at).total_seconds()
            if age > self.fragment_min_stale_sec:
                continue
            recent = _recent_bbox_tuple(state.recent_bboxes)
            if not _matches_vehicle_boxes(bbox, point, state.last_bbox, state.last_point, recent):
                continue
            iou = _bbox_iou(bbox, state.last_bbox)
            iomin = _bbox_iomin(bbox, state.last_bbox)
            near = (
                point is not None
                and state.last_point is not None
                and hypot(point[0] - state.last_point[0], point[1] - state.last_point[1]) <= 0.045
            )
            score = max(iou, iomin, 0.5 if near else 0.0)
            if score >= best_score:
                best_score = score
                best_key = key
        return best_key

    def _absorb_radius(self, object_class: str, other_class: str) -> float:
        if object_class in _VEHICLE_CLASSES and other_class in _VEHICLE_CLASSES:
            return max(self.fragment_radius, self.session_absorb_radius)
        return self.fragment_radius

    def _session_near(
        self,
        a: tuple[float, float] | None,
        b: tuple[float, float] | None,
        object_class: str,
        other_class: str,
    ) -> bool:
        if a is None or b is None:
            return False
        return hypot(a[0] - b[0], a[1] - b[1]) <= self._absorb_radius(object_class, other_class)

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
        bbox: tuple[float, float, float, float] | None = None,
        at: datetime,
    ) -> tuple[str, int, str] | None:
        """Return key of a nearby *stale* same-zone presence to absorb (ID split).

        Donor must not have been refreshed for ``fragment_min_stale_sec`` — otherwise
        two live people/cars walking through the same zone get wrongly merged.
        """
        absorb_window = max(self.fragment_window_sec, self.session_absorb_sec)
        if absorb_window <= 0:
            return None
        best_key: tuple[str, int, str] | None = None
        best_age = float("inf")
        for key, state in self._states.items():
            cam, tid, zid = key
            if cam != camera_id or zid != zone_id or tid == track_id:
                continue
            if not _classes_compatible(state.object_class, object_class):
                continue
            age = (at - state.last_seen_at).total_seconds()
            # Still receiving detections → a second real object, not a re-ID.
            if age < self.fragment_min_stale_sec:
                continue
            if age > absorb_window:
                continue
            if not self._continues_session(
                object_class=object_class,
                other_class=state.object_class,
                point=point,
                bbox=bbox,
                last_point=state.last_point,
                prev_point=state.prev_point,
                last_seen_at=state.last_seen_at,
                prev_seen_at=state.prev_seen_at,
                last_bbox=state.last_bbox,
                at=at,
                live=False,
                recent_bboxes=_recent_bbox_tuple(state.recent_bboxes),
            ):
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
        bbox: tuple[float, float, float, float] | None = None,
        at: datetime,
    ) -> bool:
        if self.fragment_window_sec <= 0 and self.session_absorb_sec <= 0:
            return False
        bucket = self._recent_leaves.get((camera_id, zone_id))
        if not bucket:
            return False
        # Drop expired leaves; consume the first spatial match so one leave
        # absorbs at most one fragmented re-enter.
        kept: list[_RecentLeave] = []
        matched = False
        max_window = max(self.fragment_window_sec, self.session_absorb_sec)
        for leave in bucket:
            age = (at - leave.left_at).total_seconds()
            if age > max_window:
                continue
            vehicles = object_class in _VEHICLE_CLASSES and leave.object_class in _VEHICLE_CLASSES
            same_box = vehicles and _matches_vehicle_boxes(
                bbox, point, leave.last_bbox, leave.point, leave.recent_bboxes
            )
            window = self.session_absorb_sec if same_box else self.fragment_window_sec
            if age > window:
                kept.append(leave)
                continue
            continues = vehicles and self._continues_session(
                object_class=object_class,
                other_class=leave.object_class,
                point=point,
                bbox=bbox,
                last_point=leave.point,
                prev_point=leave.prev_point,
                last_seen_at=leave.last_seen_at,
                prev_seen_at=leave.prev_seen_at,
                last_bbox=leave.last_bbox,
                at=at,
                live=False,
                recent_bboxes=leave.recent_bboxes,
            )
            if (
                not matched
                and _classes_compatible(leave.object_class, object_class)
                and (same_box or continues or self._session_near(point, leave.point, object_class, leave.object_class))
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
        last_seen_at: datetime | None = None,
        point: tuple[float, float] | None,
        prev_point: tuple[float, float] | None = None,
        prev_seen_at: datetime | None = None,
        last_bbox: tuple[float, float, float, float] | None = None,
        recent_bboxes: tuple[tuple[float, float, float, float], ...] = (),
    ) -> None:
        if self.fragment_window_sec <= 0 and self.session_absorb_sec <= 0:
            return
        key = (camera_id, zone_id)
        bucket = self._recent_leaves.setdefault(key, [])
        bucket.append(
            _RecentLeave(
                track_id=track_id,
                object_class=object_class,
                left_at=left_at,
                last_seen_at=last_seen_at or left_at,
                point=point,
                prev_point=prev_point,
                prev_seen_at=prev_seen_at,
                last_bbox=last_bbox,
                recent_bboxes=recent_bboxes,
            )
        )
        # Bound memory — keep only leaves that could still match.
        cutoff_age = max(self.fragment_window_sec, self.session_absorb_sec)
        self._recent_leaves[key] = [
            leave
            for leave in bucket
            if (left_at - leave.left_at).total_seconds() <= cutoff_age
        ]
