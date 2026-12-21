"""Reliability 2.5 — ground contact, trajectory, recovery, crossing, riders."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.domain.pipeline.detection_pipeline import DetectionPipeline, rider_person_track_ids
from app.domain.spatial.crossing_verification import CrossingVerifier
from app.domain.spatial.ground_contact import GroundContactEstimator
from app.domain.spatial.line_tracker import LineCrossingTracker
from app.domain.spatial.rider_association import associate_rider, confirmed_rider_person_ids
from app.domain.spatial.track_recovery import TrackRecoveryEngine
from app.domain.spatial.trajectory_reliability import TrajectoryReliabilityStore

LINE_POINTS = [[0.3, 0.5], [0.7, 0.5]]


def _ts(sec: float) -> datetime:
    return datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC) + timedelta(seconds=sec)


def test_production_pipeline_profile_is_default() -> None:
    pipe = DetectionPipeline(session_factory=None)  # type: ignore[arg-type]
    assert pipe.spatial_profile == "production"
    assert pipe.ground_contact is None
    assert pipe.track_recovery is None
    assert pipe.crossing_verifier is None


def test_ground_contact_canonical_fields_are_normalized() -> None:
    est = GroundContactEstimator(strategy="ema")
    out = est.estimate(
        camera_id="cam",
        track_id=1,
        bbox=[100, 50, 180, 250],
        frame_size=[1280, 720],
        timestamp=1.0,
        object_class="person",
        observed=True,
    )
    assert 0.0 <= out.raw_reference_point[0] <= 1.0
    assert 0.0 <= out.estimated_ground_contact[1] <= 1.0
    assert out.is_observed is True
    assert out.is_predicted is False
    assert out.observation_validity is True
    assert out.timestamp == 1.0
    assert out.strategy == "ema"


def test_all_ground_contact_strategies_emit_canonical_output() -> None:
    for strategy in (
        "ema",
        "median",
        "timestamp_adaptive",
        "motion_consistent",
        "bbox_stable",
        "combined",
    ):
        est = GroundContactEstimator(strategy=strategy)  # type: ignore[arg-type]
        last = None
        for i, y2 in enumerate((240, 242, 238, 260, 241)):
            last = est.estimate(
                camera_id="cam",
                track_id=4,
                bbox=[200, 80, 280, y2],
                frame_size=[640, 360],
                timestamp=i * 0.12,
                object_class="car",
            )
        assert last is not None
        assert last.estimated_ground_contact == last.stabilized_reference_point
        assert 0.0 <= last.reference_point_uncertainty <= 1.0
        assert 0.0 <= last.bbox_stability <= 1.0


def test_partial_visibility_does_not_invent_a_new_contact_from_box_shrink() -> None:
    est = GroundContactEstimator(strategy="bbox_stable")
    first = est.estimate(
        camera_id="cam",
        track_id=2,
        bbox=[100, 40, 160, 240],
        frame_size=[400, 400],
        timestamp=0.0,
        object_class="person",
    )
    shrunk = est.estimate(
        camera_id="cam",
        track_id=2,
        bbox=[102, 40, 158, 170],
        frame_size=[400, 400],
        timestamp=0.12,
        object_class="person",
    )
    # The visible bottom jumped up because feet disappeared. Contact y stays near
    # the previous estimate rather than following the truncated box.
    assert abs(shrunk.estimated_ground_contact[1] - first.estimated_ground_contact[1]) < 0.08
    assert shrunk.raw_reference_point[1] < first.raw_reference_point[1]


def test_predicted_observation_is_marked_and_never_valid() -> None:
    est = GroundContactEstimator(strategy="ema")
    out = est.estimate(
        camera_id="cam",
        track_id=3,
        bbox=[10, 10, 40, 80],
        frame_size=[100, 100],
        timestamp=0.4,
        object_class="person",
        observed=False,
    )
    assert out.is_predicted is True
    assert out.observation_validity is False
    assert out.reference_point_uncertainty == 1.0


def test_trajectory_uses_source_timestamps_and_does_not_fabricate_gaps() -> None:
    store = TrajectoryReliabilityStore(max_gap_sec=2.5)
    store.observe(
        camera_id="cam",
        track_id=1,
        timestamp=10.0,
        raw=(0.4, 0.6),
        stabilized=(0.4, 0.6),
        bbox=(10, 10, 40, 80),
        observed=True,
    )
    gap = store.observe(
        camera_id="cam",
        track_id=1,
        timestamp=10.2,
        raw=(0.4, 0.6),
        stabilized=(0.4, 0.6),
        bbox=(10, 10, 40, 80),
        observed=False,
    )
    assert gap.occluded is True
    assert all(not o.observed for o in gap.observations if o.predicted)
    lost = store.observe(
        camera_id="cam",
        track_id=1,
        timestamp=13.0,
        raw=(0.5, 0.4),
        stabilized=(0.5, 0.4),
        bbox=(12, 12, 42, 82),
        observed=True,
    )
    assert lost.continuity == "lost"
    assert len([o for o in lost.observations if o.observed]) == 1


def test_recovery_is_one_to_one_and_rejects_ambiguity() -> None:
    eng = TrackRecoveryEngine(max_gap_sec=1.6, max_distance=0.2)
    eng.observe_batch(
        camera_id="cam",
        timestamp=0.0,
        detections=[
            {"track_id": 1, "class": "person", "bbox": [0.10, 0.10, 0.20, 0.40]},
            {"track_id": 2, "class": "person", "bbox": [0.12, 0.11, 0.22, 0.41]},
        ],
    )
    # Both original tracks disappear.
    eng.observe_batch(camera_id="cam", timestamp=0.2, detections=[])
    recovered = eng.observe_batch(
        camera_id="cam",
        timestamp=0.5,
        detections=[{"track_id": 9, "class": "person", "bbox": [0.11, 0.10, 0.21, 0.40]}],
    )
    ids = {int(d["track_id"]) for d in recovered}
    # Two lost people near the new detection: do not merge.
    assert ids == {9}
    assert eng.accepted_recoveries == []
    assert any(not d.accepted for d in eng.uncertain)


def test_unique_recovery_keeps_original_identity() -> None:
    eng = TrackRecoveryEngine(max_gap_sec=1.6, max_distance=0.2)
    eng.observe_batch(
        camera_id="cam",
        timestamp=0.0,
        detections=[{"track_id": 5, "class": "car", "bbox": [0.30, 0.40, 0.50, 0.70]}],
    )
    eng.observe_batch(camera_id="cam", timestamp=0.3, detections=[])
    recovered = eng.observe_batch(
        camera_id="cam",
        timestamp=0.6,
        detections=[{"track_id": 18, "class": "car", "bbox": [0.31, 0.41, 0.51, 0.71]}],
    )
    assert int(recovered[0]["track_id"]) == 5
    assert recovered[0]["recovered_from"] == 18
    assert eng.accepted_recoveries


def test_opposite_direction_is_not_recovered() -> None:
    eng = TrackRecoveryEngine(max_gap_sec=1.6, max_distance=0.25)
    eng.observe_batch(
        camera_id="cam",
        timestamp=0.0,
        detections=[{"track_id": 1, "class": "person", "bbox": [0.20, 0.20, 0.30, 0.50]}],
    )
    eng.observe_batch(
        camera_id="cam",
        timestamp=0.2,
        detections=[{"track_id": 1, "class": "person", "bbox": [0.28, 0.20, 0.38, 0.50]}],
    )
    eng.observe_batch(camera_id="cam", timestamp=0.4, detections=[])
    recovered = eng.observe_batch(
        camera_id="cam",
        timestamp=0.7,
        detections=[{"track_id": 4, "class": "person", "bbox": [0.10, 0.20, 0.20, 0.50]}],
    )
    assert int(recovered[0]["track_id"]) == 4


def test_crossing_verifier_rejects_predicted_only() -> None:
    verifier = CrossingVerifier(LineCrossingTracker())
    verifier.update(
        camera_id="cam",
        track_id=1,
        line_id="gate",
        points=LINE_POINTS,
        point=(0.5, 0.7),
        at=_ts(0.0),
        observed=True,
    )
    out = verifier.update(
        camera_id="cam",
        track_id=1,
        line_id="gate",
        points=LINE_POINTS,
        point=(0.5, 0.3),
        at=_ts(0.2),
        observed=False,
        predicted_only=True,
    )
    assert out.transition is None
    assert out.rejection_reason == "predicted_only"


def test_crossing_verifier_preserves_finite_segment() -> None:
    verifier = CrossingVerifier(LineCrossingTracker())
    verifier.update(
        camera_id="cam",
        track_id=1,
        line_id="gate",
        points=LINE_POINTS,
        point=(0.1, 0.7),
        at=_ts(0.0),
        observed=True,
    )
    out = verifier.update(
        camera_id="cam",
        track_id=1,
        line_id="gate",
        points=LINE_POINTS,
        point=(0.1, 0.3),
        at=_ts(0.2),
        observed=True,
    )
    assert out.transition is None
    assert out.rejection_reason == "outside_finite_segment"


def test_first_appearance_on_line_is_not_a_crossing() -> None:
    verifier = CrossingVerifier(LineCrossingTracker())
    out = verifier.update(
        camera_id="cam",
        track_id=7,
        line_id="gate",
        points=LINE_POINTS,
        point=(0.5, 0.5),
        at=_ts(0.0),
        observed=True,
    )
    assert out.transition is None
    assert out.rejection_reason == "first_appearance_on_line"


def test_overlap_alone_does_not_establish_rider_identity() -> None:
    person = [80, 40, 200, 200]
    bike = [90, 170, 190, 250]
    ok, uncertainty, reason = associate_rider(person, bike)
    assert ok is False
    assert uncertainty >= 0.70
    assert reason == "overlap_without_rider_geometry"
    detections = [
        {"class": "motorcycle", "track_id": 7, "bbox": bike},
        {"class": "person", "track_id": 8, "bbox": person},
    ]
    assert confirmed_rider_person_ids(detections) == set()
    # Production helper still treats IoU as sufficient; experimental layer does not.
    assert 8 in rider_person_track_ids(detections)


def test_confirmed_rider_geometry_is_associated() -> None:
    detections = [
        {"class": "motorcycle", "track_id": 7, "bbox": [100, 80, 180, 220]},
        {"class": "person", "track_id": 8, "bbox": [110, 40, 175, 200]},
        {"class": "person", "track_id": 9, "bbox": [300, 40, 360, 210]},
    ]
    assert confirmed_rider_person_ids(detections) == {8}


def test_pedestrian_beside_motorcycle_is_not_a_rider() -> None:
    detections = [
        {"class": "motorcycle", "track_id": 1, "bbox": [40, 80, 120, 200]},
        {"class": "person", "track_id": 2, "bbox": [150, 40, 200, 210]},
    ]
    assert confirmed_rider_person_ids(detections) == set()
