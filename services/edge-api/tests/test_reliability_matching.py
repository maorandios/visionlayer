"""Identity-aware crossing matcher: simultaneous objects are not duplicates."""

from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location(
    "match_events",
    ROOT / "data" / "reliability-2-3" / "match_events.py",
)
mod = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(mod)


def test_simultaneous_different_objects_are_not_duplicates() -> None:
    gt = [
        {"t": 1.0, "class": "person", "direction": "a_to_b", "line_id": "L", "physical_object_id": "p1"},
        {"t": 1.0, "class": "person", "direction": "a_to_b", "line_id": "L", "physical_object_id": "p2"},
    ]
    sys_events = [
        {"t": 1.05, "object_class": "person", "direction": "a_to_b", "line_id": "L", "track_id": 11, "bbox": [10, 10, 40, 80]},
        {"t": 1.06, "object_class": "person", "direction": "a_to_b", "line_id": "L", "track_id": 12, "bbox": [80, 10, 110, 80]},
    ]
    scored = mod.match_seq(gt, sys_events)
    assert scored["true"] == 2
    assert scored["duplicate"] == 0
    assert scored["incorrect"] == 0


def test_same_track_repeat_is_duplicate() -> None:
    gt = [
        {"t": 1.0, "class": "person", "direction": "a_to_b", "line_id": "L", "physical_object_id": "p1"},
    ]
    sys_events = [
        {"t": 1.02, "object_class": "person", "direction": "a_to_b", "line_id": "L", "track_id": 7, "bbox": [10, 10, 40, 80]},
        {"t": 1.20, "object_class": "person", "direction": "a_to_b", "line_id": "L", "track_id": 7, "bbox": [12, 12, 42, 82]},
    ]
    scored = mod.match_seq(gt, sys_events)
    assert scored["true"] == 1
    assert scored["duplicate"] == 1


def test_legitimate_recross_is_not_duplicate() -> None:
    gt = [
        {"t": 1.0, "class": "person", "direction": "a_to_b", "line_id": "L", "physical_object_id": "p1"},
        {"t": 4.0, "class": "person", "direction": "b_to_a", "line_id": "L", "physical_object_id": "p1"},
    ]
    sys_events = [
        {"t": 1.05, "object_class": "person", "direction": "a_to_b", "line_id": "L", "track_id": 3, "bbox": [10, 10, 40, 80]},
        {"t": 4.04, "object_class": "person", "direction": "b_to_a", "line_id": "L", "track_id": 3, "bbox": [11, 11, 41, 81]},
    ]
    scored = mod.match_seq(gt, sys_events)
    assert scored["true"] == 2
    assert scored["duplicate"] == 0
    assert scored["missed"] == 0
