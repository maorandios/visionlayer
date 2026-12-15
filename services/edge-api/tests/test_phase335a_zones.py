"""Phase 3.3.5A — zone presence: enter vs appeared_inside, hysteresis, expire_stale."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.domain.rules.tracker import ZonePresenceTracker
from app.domain.zones.geometry import point_in_polygon

# C-shaped polygon (opening to the right). Notch around (0.5, 0.5) is outside.
C_POLYGON = [
    [0.2, 0.2],
    [0.7, 0.2],
    [0.7, 0.35],
    [0.35, 0.35],
    [0.35, 0.65],
    [0.7, 0.65],
    [0.7, 0.8],
    [0.2, 0.8],
]


def _ts(sec: float) -> datetime:
    return datetime(2026, 10, 5, 12, 0, 0, tzinfo=UTC) + timedelta(seconds=sec)


def _kinds(evs) -> list[str]:
    return [e.kind for e in evs]


def test_outside_to_inside_zone_enter() -> None:
    tracker = ZonePresenceTracker()
    kinds: list[str] = []
    for inside, t in [(False, 0.0), (True, 1.0)]:
        kinds.extend(
            _kinds(
                tracker.update(
                    camera_id="cam",
                    track_id=1,
                    zone_id="z1",
                    object_class="person",
                    inside=inside,
                    at=_ts(t),
                )
            )
        )
    assert kinds.count("zone_enter") == 1
    assert "appeared_inside" not in kinds


def test_first_observation_inside_appeared_inside_not_zone_enter() -> None:
    tracker = ZonePresenceTracker()
    kinds = _kinds(
        tracker.update(
            camera_id="cam",
            track_id=2,
            zone_id="z1",
            object_class="person",
            inside=True,
            at=_ts(0.0),
        )
    )
    assert "appeared_inside" in kinds
    assert "zone_enter" not in kinds


def test_appeared_inside_still_gets_zone_presence() -> None:
    tracker = ZonePresenceTracker()
    kinds = _kinds(
        tracker.update(
            camera_id="cam",
            track_id=3,
            zone_id="z1",
            object_class="person",
            inside=True,
            at=_ts(0.0),
        )
    )
    assert "appeared_inside" in kinds
    assert "zone_presence" in kinds


def test_inside_to_outside_after_hysteresis_zone_exit() -> None:
    tracker = ZonePresenceTracker(exit_hysteresis_sec=0.45)
    kinds: list[str] = []
    for inside, t in [(True, 0.0), (True, 0.5), (False, 1.0), (False, 1.6)]:
        kinds.extend(
            _kinds(
                tracker.update(
                    camera_id="cam",
                    track_id=4,
                    zone_id="parking",
                    object_class="car",
                    inside=inside,
                    at=_ts(t),
                )
            )
        )
    assert kinds.count("zone_exit") == 1


def test_boundary_jitter_no_exit_enter_spam() -> None:
    tracker = ZonePresenceTracker(exit_hysteresis_sec=0.45)
    kinds: list[str] = []
    # Appear inside, then flutter outside/inside faster than hysteresis
    sequence = [
        (True, 0.0),
        (True, 0.2),
        (False, 0.3),
        (True, 0.4),
        (False, 0.5),
        (True, 0.55),
        (True, 1.0),
    ]
    for inside, t in sequence:
        kinds.extend(
            _kinds(
                tracker.update(
                    camera_id="cam",
                    track_id=5,
                    zone_id="road",
                    object_class="car",
                    inside=inside,
                    at=_ts(t),
                    point=(0.5, 0.6),
                )
            )
        )
    assert kinds.count("appeared_inside") == 1
    assert kinds.count("zone_enter") == 0
    assert kinds.count("zone_exit") == 0


def test_expire_stale_without_outside_since_track_lost() -> None:
    tracker = ZonePresenceTracker()
    tracker.update(
        camera_id="cam",
        track_id=6,
        zone_id="z1",
        object_class="person",
        inside=True,
        at=_ts(0.0),
    )
    closed = tracker.expire_stale(camera_id="cam", now=_ts(5.0), max_gap_sec=2.0)
    assert len(closed) == 1
    _tid, _cls, tr = closed[0]
    assert tr.kind == "track_lost"
    assert tr.kind != "zone_exit"


def test_expire_stale_with_pending_outside_zone_exit() -> None:
    tracker = ZonePresenceTracker(exit_hysteresis_sec=0.45)
    tracker.update(
        camera_id="cam",
        track_id=7,
        zone_id="z1",
        object_class="person",
        inside=True,
        at=_ts(0.0),
    )
    # Start pending exit but do not wait out hysteresis via update
    tracker.update(
        camera_id="cam",
        track_id=7,
        zone_id="z1",
        object_class="person",
        inside=False,
        at=_ts(1.0),
    )
    closed = tracker.expire_stale(camera_id="cam", now=_ts(5.0), max_gap_sec=2.0)
    assert len(closed) == 1
    assert closed[0][2].kind == "zone_exit"


def test_concave_polygon_membership() -> None:
    # Left bar of C is inside; notch / mouth is outside
    assert point_in_polygon((0.25, 0.5), C_POLYGON) is True
    assert point_in_polygon((0.5, 0.5), C_POLYGON) is False
    assert point_in_polygon((0.55, 0.25), C_POLYGON) is True  # top arm
    assert point_in_polygon((0.55, 0.75), C_POLYGON) is True  # bottom arm
    assert point_in_polygon((0.1, 0.5), C_POLYGON) is False


def test_class_change_car_to_truck_keeps_presence() -> None:
    tracker = ZonePresenceTracker()
    first = tracker.update(
        camera_id="cam",
        track_id=42,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(0.0),
        point=(0.5, 0.5),
    )
    assert any(e.kind == "appeared_inside" for e in first)
    second = tracker.update(
        camera_id="cam",
        track_id=42,
        zone_id="road",
        object_class="truck",
        inside=True,
        at=_ts(0.5),
        point=(0.51, 0.5),
    )
    kinds = _kinds(second)
    assert "zone_presence" in kinds
    assert "zone_enter" not in kinds
    assert "appeared_inside" not in kinds
    # Same track still present
    assert tracker.duration_seconds(
        camera_id="cam", track_id=42, zone_id="road", at=_ts(0.5)
    ) is not None
