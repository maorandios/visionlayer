"""Reliability 1.0 — simultaneous crossings, finite lines, jitter, zone loss."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.domain.pipeline.detection_pipeline import rider_person_track_ids
from app.domain.rules.engine import DetectionContext, RuleSnapshot, evaluate_rules
from app.domain.rules.tracker import ZonePresenceTracker
from app.domain.spatial import SpatialEvent
from app.domain.spatial.line_tracker import LineCrossingTracker
from app.domain.spatial.lines import evaluate_crossing

LINE_POINTS = [[0.3, 0.5], [0.7, 0.5]]
LINE_A = (0.3, 0.5)
LINE_B = (0.7, 0.5)


def _ts(sec: float) -> datetime:
    return datetime(2026, 12, 19, 12, 0, 0, tzinfo=UTC) + timedelta(seconds=sec)


def _cross_tracks(n: int) -> list[tuple[int, str]]:
    lt = LineCrossingTracker(min_cross_interval_sec=0.1)
    fired: list[tuple[int, str]] = []
    for i in range(n):
        tid = 100 + i
        y0 = 0.70
        assert (
            lt.update(
                camera_id="cam",
                track_id=tid,
                line_id="gate",
                points=LINE_POINTS,
                point=(0.35 + i * 0.05, y0),
                at=_ts(0.0),
            )
            is None
        )
    for i in range(n):
        tid = 100 + i
        cross = lt.update(
            camera_id="cam",
            track_id=tid,
            line_id="gate",
            points=LINE_POINTS,
            point=(0.35 + i * 0.05, 0.30),
            at=_ts(0.2),
        )
        if cross:
            fired.append((tid, cross.direction))
            assert cross.occurrence_id
    return fired


def test_two_simultaneous_crossings_are_independent() -> None:
    fired = _cross_tracks(2)
    assert fired == [(100, "a_to_b"), (101, "a_to_b")]


def test_three_simultaneous_crossings_are_independent() -> None:
    fired = _cross_tracks(3)
    assert [tid for tid, _ in fired] == [100, 101, 102]


def test_five_simultaneous_crossings_are_independent() -> None:
    fired = _cross_tracks(5)
    assert len(fired) == 5
    assert len({tid for tid, _ in fired}) == 5
    assert all(direction == "a_to_b" for _, direction in fired)


def test_no_crossing_beyond_finite_endpoints() -> None:
    cand = evaluate_crossing((0.1, 0.7), (0.1, 0.3), LINE_A, LINE_B)
    assert cand.accepted is False
    assert cand.rejection_reason == "outside_segment"


def test_bbox_jitter_does_not_repeat_crossing() -> None:
    lt = LineCrossingTracker(min_cross_interval_sec=0.4)
    assert lt.update(camera_id="cam", track_id=1, line_id="gate", points=LINE_POINTS, point=(0.5, 0.7), at=_ts(0.0)) is None
    first = lt.update(camera_id="cam", track_id=1, line_id="gate", points=LINE_POINTS, point=(0.5, 0.3), at=_ts(0.2))
    assert first is not None
    # Tiny reverse jitter immediately after the cross must not count again.
    jitter = lt.update(camera_id="cam", track_id=1, line_id="gate", points=LINE_POINTS, point=(0.5, 0.31), at=_ts(0.25))
    assert jitter is None
    back = lt.update(camera_id="cam", track_id=1, line_id="gate", points=LINE_POINTS, point=(0.5, 0.49), at=_ts(0.30))
    assert back is None


def test_intentional_return_crossing_still_counts() -> None:
    lt = LineCrossingTracker(min_cross_interval_sec=0.4)
    seq = [(0.7, 0.0), (0.3, 0.5), (0.28, 0.9), (0.72, 1.5)]
    dirs: list[str] = []
    for y, t in seq:
        cross = lt.update(
            camera_id="cam",
            track_id=3,
            line_id="gate",
            points=LINE_POINTS,
            point=(0.5, y),
            at=_ts(t),
        )
        if cross:
            dirs.append(cross.direction)
    assert dirs == ["a_to_b", "b_to_a"]


def test_direction_filter_rejects_opposite_crossing() -> None:
    cand = evaluate_crossing((0.5, 0.7), (0.5, 0.3), LINE_A, LINE_B, required_direction="b_to_a")
    assert cand.accepted is False
    assert cand.rejection_reason == "wrong_direction"


def test_unconfirmed_prediction_is_not_a_crossing() -> None:
    lt = LineCrossingTracker()
    lt.update(camera_id="cam", track_id=1, line_id="gate", points=LINE_POINTS, point=(0.5, 0.7), at=_ts(0.0))
    cross = lt.update(
        camera_id="cam",
        track_id=1,
        line_id="gate",
        points=LINE_POINTS,
        point=(0.5, 0.3),
        at=_ts(0.2),
        observed=False,
    )
    assert cross is None
    assert any(r.rejection_reason == "unconfirmed_track" for r in lt.last_rejections)


def test_recovered_observation_within_gap_can_cross_with_both_sides() -> None:
    lt = LineCrossingTracker(max_gap_sec=2.5, min_cross_interval_sec=0.1)
    lt.update(camera_id="cam", track_id=8, line_id="gate", points=LINE_POINTS, point=(0.5, 0.7), at=_ts(0.0))
    cross = lt.update(
        camera_id="cam",
        track_id=8,
        line_id="gate",
        points=LINE_POINTS,
        point=(0.5, 0.3),
        at=_ts(1.4),
    )
    assert cross is not None
    assert cross.direction == "a_to_b"


def test_first_appearance_on_opposite_side_is_not_a_crossing() -> None:
    lt = LineCrossingTracker()
    cross = lt.update(
        camera_id="cam",
        track_id=9,
        line_id="gate",
        points=LINE_POINTS,
        point=(0.5, 0.3),
        at=_ts(0.0),
    )
    assert cross is None


def test_temporary_track_loss_is_not_physical_zone_exit() -> None:
    tracker = ZonePresenceTracker()
    tracker.update(
        camera_id="cam",
        track_id=4,
        zone_id="dock",
        object_class="car",
        inside=True,
        at=_ts(0.0),
        point=(0.4, 0.5),
    )
    closed = tracker.expire_stale(camera_id="cam", now=_ts(1.5), max_gap_sec=1.0)
    assert len(closed) == 1
    assert closed[0][2].kind == "track_lost"


def test_fragment_absorb_keeps_dwell_after_short_id_split() -> None:
    tracker = ZonePresenceTracker(fragment_window_sec=1.2, fragment_min_stale_sec=0.3)
    tracker.update(
        camera_id="cam",
        track_id=10,
        zone_id="dock",
        object_class="car",
        inside=True,
        at=_ts(0.0),
        point=(0.40, 0.50),
    )
    tracker.update(
        camera_id="cam",
        track_id=10,
        zone_id="dock",
        object_class="car",
        inside=True,
        at=_ts(0.4),
        point=(0.41, 0.50),
    )
    evs = tracker.update(
        camera_id="cam",
        track_id=77,
        zone_id="dock",
        object_class="car",
        inside=True,
        at=_ts(0.9),
        point=(0.42, 0.51),
    )
    assert all(e.kind != "appeared_inside" for e in evs)
    duration = tracker.duration_seconds(camera_id="cam", track_id=77, zone_id="dock", at=_ts(0.9))
    assert duration is not None
    assert duration >= 0.8


def test_live_neighbors_are_not_merged() -> None:
    tracker = ZonePresenceTracker(fragment_window_sec=1.2, fragment_min_stale_sec=0.3)
    tracker.update(
        camera_id="cam",
        track_id=1,
        zone_id="dock",
        object_class="person",
        inside=True,
        at=_ts(0.0),
        point=(0.40, 0.50),
    )
    evs = tracker.update(
        camera_id="cam",
        track_id=2,
        zone_id="dock",
        object_class="person",
        inside=True,
        at=_ts(0.1),
        point=(0.41, 0.50),
    )
    assert any(e.kind == "appeared_inside" for e in evs)


def test_line_cross_rule_is_cooldown_exempt_for_sibling_tracks() -> None:
    rule = RuleSnapshot(
        id="r1",
        name="cross",
        enabled=True,
        conditions={"line_id": "gate"},
        actions=[{"type": "alert", "severity": "high"}],
        cooldown_seconds=30,
        last_triggered_at=_ts(0.0),
    )
    ev = SpatialEvent(
        kind="line_cross",
        camera_id="cam",
        track_id=22,
        object_class="car",
        confidence=0.9,
        timestamp=_ts(0.2),
        line_id="gate",
        direction="a_to_b",
        occurrence_id="cross:cam:22:gate:a_to_b",
    )
    ctx = DetectionContext(
        camera_id="cam",
        object_class="car",
        track_id=22,
        confidence=0.9,
        timestamp=_ts(0.2),
        active_zone_ids=frozenset(),
        zone_durations={},
        camera_enabled=True,
        enabled_zone_ids=frozenset(),
        spatial_events=(ev,),
    )
    matches = evaluate_rules([rule], ctx)
    assert len(matches) == 1


def test_rider_person_is_not_an_independent_crossing_candidate() -> None:
    detections = [
        {"class": "motorcycle", "track_id": 7, "bbox": [100, 80, 180, 220]},
        {"class": "person", "track_id": 8, "bbox": [110, 40, 175, 200]},
        {"class": "person", "track_id": 9, "bbox": [300, 40, 360, 210]},
    ]
    assert rider_person_track_ids(detections) == {8}


def test_separated_pedestrian_is_not_treated_as_a_rider() -> None:
    detections = [
        {"class": "bicycle", "track_id": 1, "bbox": [10, 10, 40, 50]},
        {"class": "person", "track_id": 2, "bbox": [200, 10, 240, 80]},
    ]
    assert rider_person_track_ids(detections) == set()
