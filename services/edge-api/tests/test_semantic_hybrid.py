"""Phase 2.1 hybrid semantic unit tests (mock-friendly)."""

from __future__ import annotations

import numpy as np

from app.domain.semantic.color_attr import analyze_crop_color_hsv, decide_color
from app.domain.semantic.crops import clamp_bbox, extract_object_crop
from app.domain.semantic.query_parser import parse_query


def test_parse_hebrew_red_car() -> None:
    p = parse_query("מכונית אדומה")
    assert p.mode == "object"
    assert p.object_classes == ["car"]
    assert p.color == "red"
    assert p.object_query_confident is True


def test_parse_english_red_car() -> None:
    p = parse_query("Red car")
    assert p.object_classes == ["car"]
    assert p.color == "red"


def test_parse_vehicle_group() -> None:
    p = parse_query("רכב שחור")
    assert "car" in p.object_classes
    assert "truck" in p.object_classes
    assert p.color == "black"


def test_parse_bus_not_car() -> None:
    p = parse_query("אוטובוס כחול")
    assert p.object_classes == ["bus"]
    assert p.color == "blue"


def test_parse_scene_empty_road() -> None:
    p = parse_query("כביש ריק")
    assert p.mode == "scene"
    assert p.object_classes == []


def test_clamp_and_crop() -> None:
    img = np.zeros((100, 200, 3), dtype=np.uint8)
    img[20:60, 40:120] = (0, 0, 255)
    crop = extract_object_crop(img, (40, 20, 120, 60), pad_ratio=0.1)
    assert crop is not None
    assert crop.crop_width >= 24
    assert clamp_bbox((0, 0, 5, 5), width=200, height=100) is None  # too small


def test_hsv_red_dominant() -> None:
    img = np.zeros((80, 80, 3), dtype=np.uint8)
    img[:, :] = (40, 40, 220)  # BGR red-ish
    scores = analyze_crop_color_hsv(img)
    assert scores["red"] >= scores["blue"]


def test_color_reject_white_when_red_requested() -> None:
    img = np.full((80, 80, 3), 240, dtype=np.uint8)  # near white
    dec = decide_color(
        requested="red",
        object_class="car",
        crop_bgr=img,
        crop_embedding=None,
        provider=None,
    )
    assert dec.accepted is False
