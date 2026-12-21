"""Candidate tracker interface, family isolation, and predicted-output rules."""

from __future__ import annotations

from detectors.base import RawDetection
from trackers.factory import CANDIDATE_KINDS, create_tracker


def _det(cls: str, x1: float, y1: float, x2: float, y2: float, conf: float = 0.9) -> RawDetection:
    return RawDetection(cls, conf, (x1, y1, x2, y2))


def test_factory_default_is_bytetrack() -> None:
    tracker = create_tracker(kind="bytetrack", frame_rate=10.0)
    assert tracker.name == "bytetrack"


def test_candidates_keep_identity_and_family_separation() -> None:
    for kind in CANDIDATE_KINDS:
        if kind == "iou":
            continue
        tracker = create_tracker(kind=kind, frame_rate=10.0)
        tracker.reset()
        ids_person: list[int] = []
        ids_car: list[int] = []
        for i in range(8):
            out = tracker.update(
                [
                    _det("person", 20 + i, 20, 60 + i, 120),
                    _det("car", 22 + i, 40, 110 + i, 130),
                ],
                frame_size=(320, 240),
                timestamp=i / 10,
            )
            by_fam = {t.object_family or t.class_name: t.track_id for t in out}
            assert "PERSON" in by_fam or "person" in {t.class_name for t in out}
            person = next(t for t in out if t.class_name == "person")
            car = next(t for t in out if t.class_name == "car")
            ids_person.append(person.track_id)
            ids_car.append(car.track_id)
            assert person.track_id != car.track_id
            assert person.observed is True
            assert person.is_predicted is False
            assert person.is_observed is True
        assert len(set(ids_person)) == 1, kind
        assert len(set(ids_car)) == 1, kind


def test_candidates_do_not_emit_predicted_only_tracks() -> None:
    for kind in ("bytetrack", "bytetrack_ref", "ocsort", "botsort"):
        tracker = create_tracker(kind=kind, frame_rate=10.0)
        tracker.update([_det("person", 40, 40, 80, 140)], frame_size=(320, 240), timestamp=0.0)
        missing = tracker.update([], frame_size=(320, 240), timestamp=0.2)
        assert missing == [], kind


def test_vehicle_class_flicker_keeps_identity() -> None:
    for kind in ("bytetrack", "bytetrack_ref", "ocsort", "botsort"):
        tracker = create_tracker(kind=kind, frame_rate=10.0)
        ids: list[int] = []
        classes = ["car", "car", "truck", "truck", "truck", "car", "car"]
        for i, cls in enumerate(classes):
            x = 80 + i * 2
            out = tracker.update([_det(cls, x, 70, x + 80, 150)], frame_size=(320, 240), timestamp=i / 10)
            assert len(out) == 1, kind
            ids.append(out[0].track_id)
        assert len(set(ids)) == 1, kind
