"""Phase 3.3.5A — finite line-segment crossing (evaluate_crossing + LineCrossingTracker)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.domain.spatial.line_tracker import LineCrossingTracker
from app.domain.spatial.lines import (
    ENDPOINT_EPSILON,
    evaluate_crossing,
    segment_intersection,
)

# Horizontal finite segment A→B
LINE_A = (0.3, 0.5)
LINE_B = (0.7, 0.5)
LINE_POINTS = [[0.3, 0.5], [0.7, 0.5]]


def _ts(sec: float) -> datetime:
    return datetime(2026, 10, 5, 12, 0, 0, tzinfo=UTC) + timedelta(seconds=sec)


def test_valid_forward_a_to_b_mid_segment() -> None:
    # Below (positive side) → above (negative) through mid-segment x=0.5
    cand = evaluate_crossing((0.5, 0.7), (0.5, 0.3), LINE_A, LINE_B)
    assert cand.accepted is True
    assert cand.direction == "a_to_b"
    assert cand.rejection_reason is None
    assert abs(cand.intersection[0] - 0.5) < 1e-6
    assert abs(cand.intersection[1] - 0.5) < 1e-6


def test_valid_reverse_b_to_a() -> None:
    cand = evaluate_crossing((0.5, 0.3), (0.5, 0.7), LINE_A, LINE_B)
    assert cand.accepted is True
    assert cand.direction == "b_to_a"


def test_wrong_direction_rejected_when_required() -> None:
    cand = evaluate_crossing(
        (0.5, 0.7),
        (0.5, 0.3),
        LINE_A,
        LINE_B,
        required_direction="b_to_a",
    )
    assert cand.accepted is False
    assert cand.direction == "a_to_b"
    assert cand.rejection_reason == "wrong_direction"


def test_crossing_beyond_endpoint_a_rejects_outside_segment() -> None:
    """Regression: infinite-line side flip left of A must NOT count as a cross."""
    # Vertical movement at x=0.1 — infinite line would flip; finite AB rejects.
    prev, curr = (0.1, 0.7), (0.1, 0.3)
    assert segment_intersection(prev, curr, LINE_A, LINE_B) is None
    cand = evaluate_crossing(prev, curr, LINE_A, LINE_B)
    assert cand.accepted is False
    assert cand.rejection_reason == "outside_segment"
    assert cand.direction == "a_to_b"  # side flip still detected


def test_crossing_beyond_endpoint_b_rejects_outside_segment() -> None:
    prev, curr = (0.9, 0.7), (0.9, 0.3)
    assert segment_intersection(prev, curr, LINE_A, LINE_B) is None
    cand = evaluate_crossing(prev, curr, LINE_A, LINE_B)
    assert cand.accepted is False
    assert cand.rejection_reason == "outside_segment"


def test_past_endpoint_rejected_without_edge_slack() -> None:
    """Contact past the endpoint must not count — keeps lane-specific lines honest."""
    prev, curr = (0.74, 0.7), (0.74, 0.3)  # ~0.04 past endpoint B=0.7
    assert segment_intersection(prev, curr, LINE_A, LINE_B) is None
    rejected = evaluate_crossing(prev, curr, LINE_A, LINE_B)
    assert rejected.accepted is False
    assert rejected.rejection_reason == "outside_segment"


def test_adjacent_lane_does_not_fire_short_right_lane_line() -> None:
    """Regression: left-lane car must not trigger a right-lane-only Jackson line."""
    # Live user line: right lane ≈ x 0.43–0.60; false event had point x≈0.38.
    short = [[0.432, 0.624], [0.602, 0.565]]
    from app.domain.spatial.lines import edge_slack_from_bbox, normalize_line_points

    a, b = normalize_line_points(short)
    slack = edge_slack_from_bbox([400, 500, 560, 620], [1920, 1080])
    assert slack == 0.0
    left_lane = evaluate_crossing((0.38, 0.55), (0.38, 0.70), a, b, edge_slack=slack)
    assert left_lane.accepted is False
    assert left_lane.rejection_reason == "outside_segment"
    # Same motion inside the drawn segment still counts.
    on_lane = evaluate_crossing((0.52, 0.55), (0.52, 0.70), a, b, edge_slack=slack)
    assert on_lane.accepted is True


def test_crossing_near_endpoint_within_epsilon_accepted() -> None:
    # Parametric u ≈ -ENDPOINT_EPSILON/2 on AB → still inside [−eps, 1+eps]
    # u = (x - 0.3) / 0.4; want u = -ENDPOINT_EPSILON / 2
    u = -ENDPOINT_EPSILON / 2
    x = LINE_A[0] + u * (LINE_B[0] - LINE_A[0])
    cand = evaluate_crossing((x, 0.7), (x, 0.3), LINE_A, LINE_B)
    assert cand.accepted is True
    assert cand.direction == "a_to_b"
    hit = segment_intersection((x, 0.7), (x, 0.3), LINE_A, LINE_B)
    assert hit is not None


def test_parallel_movement_no_cross() -> None:
    # Same side, move parallel to the line
    cand = evaluate_crossing((0.4, 0.7), (0.6, 0.7), LINE_A, LINE_B)
    assert cand.accepted is False
    assert cand.rejection_reason in {"no_side_flip", "jitter"}


def test_approach_then_retreat_no_cross() -> None:
    # Approach from below toward line, then retreat — never flip past hysteresis
    approach = evaluate_crossing((0.5, 0.8), (0.5, 0.55), LINE_A, LINE_B)
    assert approach.accepted is False
    retreat = evaluate_crossing((0.5, 0.55), (0.5, 0.8), LINE_A, LINE_B)
    assert retreat.accepted is False


def test_stationary_jitter_near_line_no_cross() -> None:
    # Tiny oscillations around the line — insufficient movement / hysteresis
    for prev, curr in [
        ((0.5, 0.502), (0.5, 0.498)),
        ((0.5, 0.501), (0.5, 0.499)),
        ((0.5, 0.505), (0.5, 0.504)),
    ]:
        cand = evaluate_crossing(prev, curr, LINE_A, LINE_B)
        assert cand.accepted is False
        assert cand.rejection_reason in {"insufficient_movement", "jitter", "no_side_flip"}


def test_fast_crossing_between_two_observations_accepted() -> None:
    # Large jump that still intersects the finite segment
    cand = evaluate_crossing((0.55, 0.9), (0.55, 0.1), LINE_A, LINE_B)
    assert cand.accepted is True
    assert cand.direction == "a_to_b"
    assert segment_intersection((0.55, 0.9), (0.55, 0.1), LINE_A, LINE_B) is not None


def test_long_observation_gap_re_inits_without_cross() -> None:
    lt = LineCrossingTracker(min_cross_interval_sec=0.1, max_gap_sec=2.0)
    # Seed below the line
    assert (
        lt.update(
            camera_id="cam",
            track_id=1,
            line_id="gate",
            points=LINE_POINTS,
            point=(0.5, 0.7),
            at=_ts(0.0),
        )
        is None
    )
    # Gap > max_gap_sec then appear on the other side — re-init, no fabricated cross
    cross = lt.update(
        camera_id="cam",
        track_id=1,
        line_id="gate",
        points=LINE_POINTS,
        point=(0.5, 0.3),
        at=_ts(3.0),
    )
    assert cross is None
    assert any(r.rejection_reason == "gap_too_large" for r in lt.last_rejections)


def test_init_on_line_then_leave_no_false_cross() -> None:
    """Init on the line then leave one side — no immediate false cross."""
    lt = LineCrossingTracker(min_cross_interval_sec=0.1)
    # First observation essentially on the line
    assert (
        lt.update(
            camera_id="cam",
            track_id=2,
            line_id="gate",
            points=LINE_POINTS,
            point=(0.5, 0.5),
            at=_ts(0.0),
        )
        is None
    )
    assert any(r.rejection_reason == "init_on_line" for r in lt.last_rejections)
    # Leave to one side only — no flip across both sides with intersection
    cross = lt.update(
        camera_id="cam",
        track_id=2,
        line_id="gate",
        points=LINE_POINTS,
        point=(0.5, 0.7),
        at=_ts(0.2),
    )
    assert cross is None


def test_multiple_legitimate_crossings_with_interval() -> None:
    lt = LineCrossingTracker(min_cross_interval_sec=0.4)
    sequence = [
        (0.7, 0.0),  # init below
        (0.3, 0.5),  # a_to_b
        (0.25, 0.9),
        (0.7, 1.5),  # b_to_a (after interval)
        (0.75, 1.8),
        (0.3, 2.3),  # a_to_b again
    ]
    dirs: list[str] = []
    for y, t in sequence:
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
    assert dirs == ["a_to_b", "b_to_a", "a_to_b"]


def test_two_track_ids_crossing_consecutively_both_fire() -> None:
    lt = LineCrossingTracker(min_cross_interval_sec=0.1)
    fired: list[tuple[int, str]] = []
    for tid, y, t in [
        (10, 0.7, 0.0),
        (10, 0.3, 0.2),  # track 10 a_to_b
        (20, 0.7, 0.25),
        (20, 0.3, 0.4),  # track 20 a_to_b
    ]:
        cross = lt.update(
            camera_id="cam",
            track_id=tid,
            line_id="gate",
            points=LINE_POINTS,
            point=(0.5, y),
            at=_ts(t),
        )
        if cross:
            fired.append((tid, cross.direction))
    assert fired == [(10, "a_to_b"), (20, "a_to_b")]


def test_short_line_gradual_crawl_still_fires() -> None:
    """Regression: short counting lines must not inflate hysteresis via raw cross-product."""
    # Same length scale as live Jackson lines (~0.18).
    short = [[0.40, 0.60], [0.55, 0.55]]
    lt = LineCrossingTracker(min_cross_interval_sec=0.1)
    # Crawl across with small steps including near-line samples.
    path = [
        (0.48, 0.70, 0.0),
        (0.48, 0.64, 0.1),
        (0.48, 0.60, 0.2),  # near line — must not poison anchor
        (0.48, 0.57, 0.3),
        (0.48, 0.50, 0.4),  # clear other side
    ]
    cross = None
    for x, y, t in path:
        cross = lt.update(
            camera_id="cam",
            track_id=5,
            line_id="short",
            points=short,
            point=(x, y),
            at=_ts(t),
        ) or cross
    assert cross is not None
    assert cross.direction in {"a_to_b", "b_to_a"}
    assert cross.intersection is not None


def test_line_side_is_length_normalized() -> None:
    from app.domain.spatial.lines import line_side

    long_a, long_b = (0.0, 0.5), (1.0, 0.5)
    short_a, short_b = (0.4, 0.5), (0.6, 0.5)
    # Same perpendicular offset 0.02 below the horizontal line.
    p = (0.5, 0.52)
    assert abs(line_side(p, long_a, long_b) - line_side(p, short_a, short_b)) < 1e-9
    assert abs(line_side(p, long_a, long_b) - 0.02) < 1e-9
