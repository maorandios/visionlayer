"""Reliability 1.0 — conservative vehicle merge keeps distinct overlapping cars."""

from __future__ import annotations

from detectors.base import RawDetection
from detectors.yolox_onnx import (
    _collapse_confused_classes,
    _collapse_conservative,
    apply_class_collapse,
    vehicle_merge_mode,
)


def test_legacy_center_rule_can_drop_nearby_car() -> None:
    bus = RawDetection("bus", 0.78, (833.0, 333.0, 1079.0, 553.0))
    car = RawDetection("car", 0.79, (789.0, 293.0, 843.0, 340.0))
    legacy = _collapse_confused_classes([bus, car], iou_thr=0.45, contain_thr=0.55)
    assert len(legacy) == 1
    assert legacy[0].class_name == "bus"


def test_conservative_keeps_car_beside_bus() -> None:
    bus = RawDetection("bus", 0.78, (833.0, 333.0, 1079.0, 553.0))
    car = RawDetection("car", 0.79, (789.0, 293.0, 843.0, 340.0))
    out = _collapse_conservative([bus, car])
    assert {d.class_name for d in out} == {"bus", "car"}


def test_conservative_still_suppresses_nested_headlight_twin() -> None:
    truck = RawDetection("truck", 0.64, (200.0, 80.0, 520.0, 420.0))
    car = RawDetection("car", 0.82, (280.0, 300.0, 400.0, 400.0))
    out = _collapse_conservative([truck, car])
    assert len(out) == 1
    assert out[0].class_name == "truck"


def test_conservative_still_suppresses_front_box_mostly_inside_bus() -> None:
    bus = RawDetection("bus", 0.70, (100.0, 50.0, 400.0, 350.0))
    car = RawDetection("car", 0.85, (180.0, 280.0, 320.0, 380.0))
    out = _collapse_conservative([bus, car])
    assert len(out) == 1
    assert out[0].class_name == "bus"


def test_conservative_does_not_merge_two_separate_cars() -> None:
    dets = [
        RawDetection("car", 0.80, (50.0, 100.0, 120.0, 180.0)),
        RawDetection("car", 0.79, (200.0, 100.0, 270.0, 180.0)),
    ]
    assert len(_collapse_conservative(dets)) == 2


def test_default_merge_mode_is_conservative(monkeypatch) -> None:
    monkeypatch.delenv("VISION_VEHICLE_MERGE", raising=False)
    assert vehicle_merge_mode() == "conservative"
    bus = RawDetection("bus", 0.78, (833.0, 333.0, 1079.0, 553.0))
    car = RawDetection("car", 0.79, (789.0, 293.0, 843.0, 340.0))
    out = apply_class_collapse([bus, car])
    assert len(out) == 2


def test_rollback_legacy_merge_mode(monkeypatch) -> None:
    monkeypatch.setenv("VISION_VEHICLE_MERGE", "legacy")
    bus = RawDetection("bus", 0.78, (833.0, 333.0, 1079.0, 553.0))
    car = RawDetection("car", 0.79, (789.0, 293.0, 843.0, 340.0))
    out = apply_class_collapse([bus, car])
    assert len(out) == 1
