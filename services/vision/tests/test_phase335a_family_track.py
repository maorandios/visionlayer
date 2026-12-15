"""Phase 3.3.5A — family-aware ByteTrack: class flicker keeps track_id within family."""

from __future__ import annotations

from detectors.base import RawDetection
from trackers.bytetrack_adapter import ByteTrackAdapter


def _det(cls: str, x1: float, y1: float, x2: float, y2: float, conf: float = 0.9) -> RawDetection:
    return RawDetection(cls, conf, (x1, y1, x2, y2))


def test_car_truck_car_keeps_same_track_id() -> None:
    tracker = ByteTrackAdapter(frame_rate=10.0)
    tracker.reset()
    ids: list[int] = []
    classes = ["car", "car", "truck", "truck", "truck", "car", "car", "car"]
    for i, cls in enumerate(classes):
        x = 100 + i * 2
        out = tracker.update(
            [_det(cls, x, 80, x + 80, 160)],
            frame_size=(640, 480),
            timestamp=i / 10,
        )
        assert len(out) == 1
        ids.append(out[0].track_id)
    assert len(set(ids)) == 1


def test_truck_bus_truck_keeps_same_track_id() -> None:
    tracker = ByteTrackAdapter(frame_rate=10.0)
    tracker.reset()
    ids: list[int] = []
    classes = ["truck", "truck", "bus", "bus", "bus", "truck", "truck", "truck"]
    for i, cls in enumerate(classes):
        x = 120 + i * 2
        out = tracker.update(
            [_det(cls, x, 90, x + 90, 170)],
            frame_size=(640, 480),
            timestamp=i / 10,
        )
        assert len(out) == 1
        ids.append(out[0].track_id)
    assert len(set(ids)) == 1


def test_two_adjacent_cars_keep_distinct_ids_despite_class_flicker() -> None:
    tracker = ByteTrackAdapter(frame_rate=10.0)
    tracker.reset()
    left_ids: list[int] = []
    right_ids: list[int] = []
    # Left flickers car/truck; right stays car — must remain two tracks
    left_cls = ["car", "truck", "car", "truck", "car", "truck", "car", "car"]
    for i, lcls in enumerate(left_cls):
        out = tracker.update(
            [
                _det(lcls, 20 + i, 40, 70 + i, 120),
                _det("car", 200 + i, 40, 250 + i, 120),
            ],
            frame_size=(640, 480),
            timestamp=i / 10,
        )
        assert len(out) == 2
        ordered = sorted(out, key=lambda t: t.bbox[0])
        left_ids.append(ordered[0].track_id)
        right_ids.append(ordered[1].track_id)
    assert len(set(left_ids)) == 1
    assert len(set(right_ids)) == 1
    assert left_ids[0] != right_ids[0]


def test_person_and_motorcycle_overlapping_keep_distinct_ids() -> None:
    tracker = ByteTrackAdapter(frame_rate=10.0)
    tracker.reset()
    person_ids: list[int] = []
    moto_ids: list[int] = []
    for i in range(10):
        out = tracker.update(
            [
                _det("person", 100 + i, 50, 150 + i, 200),
                _det("motorcycle", 105 + i, 120, 180 + i, 200),  # overlapping
            ],
            frame_size=(640, 480),
            timestamp=i / 10,
        )
        assert len(out) == 2
        by_cls = {t.class_name: t.track_id for t in out}
        # Stabilized class may briefly lag; fall back to object_family
        person = next(t for t in out if t.class_name == "person" or t.object_family == "PERSON")
        moto = next(
            t for t in out if t.class_name == "motorcycle" or t.object_family == "VEHICLE"
        )
        person_ids.append(person.track_id)
        moto_ids.append(moto.track_id)
        assert person.track_id != moto.track_id
    assert len(set(person_ids)) == 1
    assert len(set(moto_ids)) == 1
    assert person_ids[0] != moto_ids[0]


def test_person_identity_stable() -> None:
    tracker = ByteTrackAdapter(frame_rate=10.0)
    tracker.reset()
    ids: list[int] = []
    for i in range(15):
        x = 50 + i * 3
        out = tracker.update(
            [_det("person", x, 30, x + 40, 150)],
            frame_size=(640, 480),
            timestamp=i / 10,
        )
        assert len(out) == 1
        assert out[0].class_name == "person"
        ids.append(out[0].track_id)
    assert len(set(ids)) == 1
