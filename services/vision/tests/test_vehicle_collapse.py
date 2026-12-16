"""Vehicle look-alike collapse: car/truck/bus must not double-fire the same object."""

from __future__ import annotations

from detectors.base import RawDetection
from detectors.yolox_onnx import _collapse_confused_classes


def test_overlapping_car_and_truck_keeps_truck() -> None:
    dets = [
        RawDetection("car", 0.72, (100.0, 100.0, 220.0, 200.0)),
        RawDetection("truck", 0.81, (95.0, 90.0, 230.0, 210.0)),
    ]
    out = _collapse_confused_classes(dets, iou_thr=0.45, contain_thr=0.55)
    assert len(out) == 1
    assert out[0].class_name == "truck"


def test_partial_car_inside_bus_suppressed_by_containment() -> None:
    # Small frontal "car" box nested in a large bus — classic night false twin.
    bus = RawDetection("bus", 0.70, (80.0, 40.0, 280.0, 320.0))
    car = RawDetection("car", 0.78, (140.0, 220.0, 240.0, 310.0))
    out = _collapse_confused_classes([bus, car], iou_thr=0.45, contain_thr=0.55)
    assert len(out) == 1
    assert out[0].class_name == "bus"


def test_near_tie_prefers_bus_over_car() -> None:
    dets = [
        RawDetection("car", 0.74, (100.0, 100.0, 240.0, 220.0)),
        RawDetection("bus", 0.73, (105.0, 95.0, 245.0, 225.0)),
    ]
    out = _collapse_confused_classes(dets, iou_thr=0.45, contain_thr=0.55)
    assert len(out) == 1
    assert out[0].class_name == "bus"


def test_two_separate_cars_not_merged() -> None:
    dets = [
        RawDetection("car", 0.80, (50.0, 100.0, 120.0, 180.0)),
        RawDetection("car", 0.79, (200.0, 100.0, 270.0, 180.0)),
    ]
    out = _collapse_confused_classes(dets, iou_thr=0.45, contain_thr=0.55)
    assert len(out) == 2


def test_person_and_car_not_merged() -> None:
    dets = [
        RawDetection("person", 0.85, (140.0, 80.0, 190.0, 220.0)),
        RawDetection("car", 0.80, (100.0, 120.0, 240.0, 230.0)),
    ]
    out = _collapse_confused_classes(dets, iou_thr=0.45, contain_thr=0.55)
    assert {d.class_name for d in out} == {"person", "car"}


def test_bike_moto_still_collapsed() -> None:
    dets = [
        RawDetection("bicycle", 0.60, (100.0, 100.0, 160.0, 200.0)),
        RawDetection("motorcycle", 0.70, (105.0, 105.0, 165.0, 205.0)),
    ]
    out = _collapse_confused_classes(dets, iou_thr=0.45, contain_thr=0.55)
    assert len(out) == 1
    assert out[0].class_name == "motorcycle"


def test_high_conf_headlight_car_yields_to_large_truck() -> None:
    """Night bus: tiny bright 'car' on grille must not survive beside the body box."""
    truck = RawDetection("truck", 0.64, (200.0, 80.0, 520.0, 420.0))
    car = RawDetection("car", 0.82, (280.0, 300.0, 400.0, 400.0))
    out = _collapse_confused_classes([truck, car], iou_thr=0.45, contain_thr=0.55)
    assert len(out) == 1
    assert out[0].class_name == "truck"


def test_front_car_center_inside_bus_low_iou() -> None:
    """Headlight box mostly below bus mid-body — IoU low, center still inside."""
    bus = RawDetection("bus", 0.70, (100.0, 50.0, 400.0, 350.0))
    car = RawDetection("car", 0.85, (180.0, 280.0, 320.0, 380.0))
    out = _collapse_confused_classes([bus, car], iou_thr=0.45, contain_thr=0.55)
    assert len(out) == 1
    assert out[0].class_name == "bus"
