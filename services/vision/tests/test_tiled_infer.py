"""Unit tests for Phase 3.3.3 tiled inference helpers."""

from __future__ import annotations

import numpy as np

from detectors.base import RawDetection
from detectors.tiled_infer import (
    make_overlapping_tiles,
    merge_detections,
    offset_detections,
    parse_tile_mode,
    run_tiled_detection,
)


def test_parse_tile_mode():
    assert parse_tile_mode("full_tiles4") == "full_tiles4"
    assert parse_tile_mode("FULL-6") == "full_tiles6"
    assert parse_tile_mode("bogus") == "none"


def test_tiles_cover_frame_with_overlap():
    tiles = make_overlapping_tiles(1920, 1080, cols=2, rows=2, overlap=0.2)
    assert len(tiles) == 4
    # Cover corners
    assert any(t.x1 == 0 and t.y1 == 0 for t in tiles)
    assert any(t.x2 == 1920 and t.y2 == 1080 for t in tiles)
    # Overlap on x: left tile and right tile share pixels
    left = [t for t in tiles if t.x1 == 0][0]
    right = [t for t in tiles if t.x2 == 1920][0]
    assert left.x2 > right.x1


def test_six_tiles_landscape():
    tiles = make_overlapping_tiles(1920, 1080, cols=3, rows=2, overlap=0.2)
    assert len(tiles) == 6


def test_offset_and_merge_dedups_across_tiles():
    # Same person detected in two overlapping tiles with offset coords
    a = RawDetection("person", 0.8, (100.0, 100.0, 140.0, 200.0))
    b = RawDetection("person", 0.7, (105.0, 102.0, 142.0, 198.0))  # high IoU
    car = RawDetection("car", 0.9, (500.0, 500.0, 600.0, 560.0))
    merged = merge_detections([a, b, car], iou_thr=0.45)
    persons = [d for d in merged if d.class_name == "person"]
    cars = [d for d in merged if d.class_name == "car"]
    assert len(persons) == 1 and persons[0].confidence == 0.8
    assert len(cars) == 1


def test_run_tiled_maps_boxes_to_full_frame():
    img = np.zeros((200, 400, 3), dtype=np.uint8)

    def fake_detect(crop):
        h, w = crop.shape[:2]
        # Always emit a box in crop-local coords near top-left of the crop
        return [RawDetection("person", 0.9, (10.0, 10.0, 30.0, 50.0))]

    dets, info = run_tiled_detection(img, fake_detect, mode="tiles4", overlap=0.2)
    assert info["forward_passes"] == 4
    assert info["tiles"] == 4
    assert len(dets) >= 1
    # At least one detection should be offset away from (10,10) due to non-origin tiles
    xs = [d.bbox[0] for d in dets]
    assert max(xs) > 10.0


def test_offset_detections():
    d = RawDetection("car", 0.5, (1.0, 2.0, 3.0, 4.0))
    out = offset_detections([d], 100, 50)
    assert out[0].bbox == (101.0, 52.0, 103.0, 54.0)
