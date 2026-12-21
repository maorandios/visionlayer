"""Unit tests for spatial events, line crossing, dwell, counters, and rule triggers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.domain.counters import CounterStore, compare_threshold
from app.domain.rules.engine import DetectionContext, RuleSnapshot, evaluate_rule, evaluate_rules
from app.domain.rules.tracker import ZonePresenceTracker
from app.domain.spatial import SpatialEvent
from app.domain.spatial.line_tracker import LineCrossingTracker
from app.domain.spatial.lines import crossing_direction, direction_matches, line_side


def _ts(sec: float) -> datetime:
    return datetime(2026, 10, 5, 12, 0, 0, tzinfo=UTC) + timedelta(seconds=sec)


def test_zone_enter_fires_once_on_outside_to_inside() -> None:
    tracker = ZonePresenceTracker()
    outs: list[str] = []
    for inside, t in [(False, 0), (True, 1), (True, 2), (True, 3)]:
        evs = tracker.update(
            camera_id="cam",
            track_id=1,
            zone_id="z1",
            object_class="person",
            inside=inside,
            at=_ts(t),
        )
        outs.extend(e.kind for e in evs)
    assert outs.count("zone_enter") == 1


def test_zone_reentry_two_enters() -> None:
    # Outside must last longer than exit hysteresis (~0.45s) to count as a real leave.
    tracker = ZonePresenceTracker()
    enters = 0
    for inside, t in [(False, 0), (True, 1), (False, 2), (False, 2.6), (True, 3.5)]:
        evs = tracker.update(
            camera_id="cam",
            track_id=7,
            zone_id="warehouse",
            object_class="person",
            inside=inside,
            at=_ts(t),
        )
        enters += sum(1 for e in evs if e.kind == "zone_enter")
    assert enters == 2


def test_zone_boundary_flutter_does_not_reenter() -> None:
    """Brief outside blips (< hysteresis) must not emit exit+enter spam."""
    tracker = ZonePresenceTracker(exit_hysteresis_sec=0.45)
    kinds: list[str] = []
    # Enter, then flutter outside/inside faster than hysteresis
    sequence = [
        (True, 0.0),
        (True, 0.2),
        (False, 0.3),
        (True, 0.4),
        (False, 0.5),
        (True, 0.55),
        (True, 1.0),
    ]
    for inside, t in sequence:
        evs = tracker.update(
            camera_id="cam",
            track_id=4,
            zone_id="road",
            object_class="car",
            inside=inside,
            at=_ts(t),
            point=(0.5, 0.6),
        )
        kinds.extend(e.kind for e in evs)
    # First observation starts inside — appeared_inside, not zone_enter.
    assert kinds.count("appeared_inside") == 1
    assert kinds.count("zone_enter") == 0
    assert kinds.count("zone_exit") == 0


def test_track_id_split_while_inside_does_not_reenter() -> None:
    """ByteTrack ID change mid-zone must not emit a second appeared_inside/enter."""
    tracker = ZonePresenceTracker(
        fragment_window_sec=1.2,
        fragment_radius=0.04,
        fragment_min_stale_sec=0.3,
    )
    appeared = 0
    enters = 0
    # Track 10 appears inside then goes silent (lost) while still "in"
    for t in (0.0, 0.3, 0.5):
        evs = tracker.update(
            camera_id="cam",
            track_id=10,
            zone_id="road",
            object_class="car",
            inside=True,
            at=_ts(t),
            point=(0.48, 0.55),
        )
        appeared += sum(1 for e in evs if e.kind == "appeared_inside")
        enters += sum(1 for e in evs if e.kind == "zone_enter")
    # Same car reappears as track 99 after donor is stale (≥0.3s)
    evs = tracker.update(
        camera_id="cam",
        track_id=99,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(0.9),
        point=(0.50, 0.56),
    )
    appeared += sum(1 for e in evs if e.kind == "appeared_inside")
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    assert appeared == 1
    assert enters == 0
    assert tracker.duration_seconds(camera_id="cam", track_id=10, zone_id="road", at=_ts(0.9)) is None
    assert tracker.duration_seconds(camera_id="cam", track_id=99, zone_id="road", at=_ts(0.9)) is not None


def test_track_id_split_after_brief_exit_does_not_reenter() -> None:
    """Lost track → exit → new ID nearby within fragment window → no second enter."""
    tracker = ZonePresenceTracker(
        exit_hysteresis_sec=0.45,
        fragment_window_sec=1.2,
        fragment_radius=0.04,
    )
    appeared = 0
    enters = 0
    exits = 0
    seq = [
        (10, True, 0.0, (0.4, 0.5)),
        (10, True, 0.5, (0.42, 0.5)),
        (10, False, 1.0, (0.43, 0.52)),
        (10, False, 1.6, (0.44, 0.53)),  # confirmed exit
        (22, True, 2.0, (0.45, 0.55)),  # fragmented reappear (within 0.04)
    ]
    for tid, inside, t, pt in seq:
        evs = tracker.update(
            camera_id="cam",
            track_id=tid,
            zone_id="road",
            object_class="car",
            inside=inside,
            at=_ts(t),
            point=pt,
        )
        appeared += sum(1 for e in evs if e.kind == "appeared_inside")
        enters += sum(1 for e in evs if e.kind == "zone_enter")
        exits += sum(1 for e in evs if e.kind == "zone_exit")
    assert appeared == 1
    assert enters == 0
    assert exits == 1


def test_two_distinct_cars_still_get_two_enters() -> None:
    """Far-apart cars in the same zone must not be coalesced."""
    tracker = ZonePresenceTracker()
    appeared = 0
    for tid, pt, t in [(1, (0.2, 0.5), 0.0), (2, (0.8, 0.5), 0.3)]:
        evs = tracker.update(
            camera_id="cam",
            track_id=tid,
            zone_id="road",
            object_class="car",
            inside=True,
            at=_ts(t),
            point=pt,
        )
        appeared += sum(1 for e in evs if e.kind == "appeared_inside")
    assert appeared == 2


def test_late_detected_second_object_counts_as_zone_enter() -> None:
    """After bootstrap, a second object first seen already inside is a real entry."""
    tracker = ZonePresenceTracker(late_entry_bootstrap_sec=1.0)
    kinds: list[str] = []
    # Scene starts with one car already accounted for outside → inside.
    for inside, t, pt in (
        (False, 0.0, (0.20, 0.20)),
        (True, 1.2, (0.45, 0.50)),
    ):
        evs = tracker.update(
            camera_id="cam",
            track_id=1,
            zone_id="road",
            object_class="car",
            inside=inside,
            at=_ts(t),
            point=pt,
        )
        kinds.extend(e.kind for e in evs)
    # Sibling car is first confirmed only after it is already inside.
    evs = tracker.update(
        camera_id="cam",
        track_id=2,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(1.3),
        point=(0.62, 0.58),
    )
    kinds.extend(e.kind for e in evs)
    assert kinds.count("zone_enter") == 2
    enter_reasons = [
        e.reason
        for e in tracker.update(
            camera_id="cam",
            track_id=2,
            zone_id="road",
            object_class="car",
            inside=True,
            at=_ts(1.4),
            point=(0.63, 0.59),
        )
        if e.kind == "zone_enter"
    ]
    assert enter_reasons == []


def test_bootstrap_first_seen_inside_stays_appeared_inside() -> None:
    tracker = ZonePresenceTracker(late_entry_bootstrap_sec=1.0)
    kinds: list[str] = []
    for tid, t, pt in ((1, 0.0, (0.40, 0.50)), (2, 0.3, (0.62, 0.58))):
        evs = tracker.update(
            camera_id="cam",
            track_id=tid,
            zone_id="road",
            object_class="car",
            inside=True,
            at=_ts(t),
            point=pt,
        )
        kinds.extend(e.kind for e in evs)
    assert kinds.count("appeared_inside") == 2
    assert kinds.count("zone_enter") == 0


def test_outside_handoff_recovers_enter_after_id_swap() -> None:
    """Track A seen outside, then a new ID appears inside → one zone_enter."""
    tracker = ZonePresenceTracker(late_entry_bootstrap_sec=1.0, outside_handoff_sec=2.0)
    tracker.update(
        camera_id="cam",
        track_id=10,
        zone_id="road",
        object_class="car",
        inside=False,
        at=_ts(0.0),
        point=(0.20, 0.20),
    )
    evs = tracker.update(
        camera_id="cam",
        track_id=44,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(0.4),
        point=(0.45, 0.50),
    )
    assert any(e.kind == "zone_enter" and e.reason == "outside_handoff" for e in evs)
    assert all(e.kind != "appeared_inside" for e in evs)


def test_lost_inside_reacquire_does_not_reenter_after_expiry() -> None:
    tracker = ZonePresenceTracker(
        fragment_window_sec=1.2,
        fragment_radius=0.04,
        lost_absorb_sec=5.0,
        late_entry_bootstrap_sec=1.0,
    )
    enters = 0
    tracker.update(
        camera_id="cam",
        track_id=10,
        zone_id="road",
        object_class="car",
        inside=False,
        at=_ts(0.0),
        point=(0.20, 0.20),
    )
    evs = tracker.update(
        camera_id="cam",
        track_id=10,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(1.2),
        point=(0.48, 0.55),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    closed = tracker.expire_stale(camera_id="cam", now=_ts(6.5), max_gap_sec=5.0)
    assert closed and closed[0][2].kind == "track_lost"
    evs = tracker.update(
        camera_id="cam",
        track_id=99,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(6.7),
        point=(0.50, 0.56),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    assert enters == 1
    assert all(e.kind != "appeared_inside" for e in evs)
    assert tracker.duration_seconds(camera_id="cam", track_id=99, zone_id="road", at=_ts(6.7)) is not None


def test_id_split_after_multi_second_gap_does_not_reenter() -> None:
    """Distant vehicles often drop for several seconds; the same stay is not a new entry."""
    tracker = ZonePresenceTracker(late_entry_bootstrap_sec=1.0)
    enters = 0
    tracker.update(
        camera_id="cam",
        track_id=10,
        zone_id="road",
        object_class="car",
        inside=False,
        at=_ts(0.0),
        point=(0.27, 0.29),
    )
    evs = tracker.update(
        camera_id="cam",
        track_id=10,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(1.2),
        point=(0.275, 0.306),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    # New ID is first seen outside, then inside — the live duplicate-alert pattern.
    tracker.update(
        camera_id="cam",
        track_id=20,
        zone_id="road",
        object_class="car",
        inside=False,
        at=_ts(4.0),
        point=(0.272, 0.298),
    )
    evs = tracker.update(
        camera_id="cam",
        track_id=20,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(4.2),
        point=(0.271, 0.303),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    tracker.update(
        camera_id="cam",
        track_id=30,
        zone_id="road",
        object_class="car",
        inside=False,
        at=_ts(7.4),
        point=(0.276, 0.300),
    )
    evs = tracker.update(
        camera_id="cam",
        track_id=30,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(7.6),
        point=(0.279, 0.307),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    assert enters == 1
    assert tracker.duration_seconds(camera_id="cam", track_id=30, zone_id="road", at=_ts(7.6)) is not None


def test_vehicle_reid_with_motion_jump_does_not_reenter() -> None:
    tracker = ZonePresenceTracker(late_entry_bootstrap_sec=1.0)
    enters = 0
    tracker.update(
        camera_id="cam",
        track_id=53,
        zone_id="road",
        object_class="car",
        inside=False,
        at=_ts(0.0),
        point=(0.24, 0.28),
    )
    evs = tracker.update(
        camera_id="cam",
        track_id=53,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(1.2),
        point=(0.242, 0.305),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    evs = tracker.update(
        camera_id="cam",
        track_id=54,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(1.7),
        point=(0.252, 0.367),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    assert enters == 1
    assert all(e.kind != "zone_enter" for e in evs)


def test_fast_vehicle_id_split_follows_motion_without_reenter() -> None:
    """A vehicle can move farther than the static radius between ID swaps."""
    tracker = ZonePresenceTracker(late_entry_bootstrap_sec=1.0)
    enters = 0
    seq = [
        (26, False, 0.0, (0.50, 0.74), (820, 620, 980, 780)),
        (26, True, 1.2, (0.488, 0.682), (800, 560, 980, 740)),
        (26, True, 1.5, (0.460, 0.610), (760, 500, 930, 680)),
    ]
    for tid, inside, t, pt, box in seq:
        evs = tracker.update(
            camera_id="cam",
            track_id=tid,
            zone_id="road",
            object_class="car",
            inside=inside,
            at=_ts(t),
            point=pt,
            bbox=box,
        )
        enters += sum(1 for e in evs if e.kind == "zone_enter")
    evs = tracker.update(
        camera_id="cam",
        track_id=28,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(2.1),
        point=(0.400, 0.500),
        bbox=(720, 400, 880, 580),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    assert enters == 1
    assert all(e.kind != "zone_enter" for e in evs)


def test_live_duplicate_vehicle_boxes_do_not_double_enter() -> None:
    tracker = ZonePresenceTracker(late_entry_bootstrap_sec=1.0)
    enters = 0
    tracker.update(
        camera_id="cam",
        track_id=31,
        zone_id="road",
        object_class="car",
        inside=False,
        at=_ts(0.0),
        point=(0.40, 0.50),
        bbox=(500, 400, 640, 560),
    )
    evs = tracker.update(
        camera_id="cam",
        track_id=31,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(1.2),
        point=(0.396, 0.460),
        bbox=(490, 360, 630, 520),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    evs = tracker.update(
        camera_id="cam",
        track_id=33,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(1.25),
        point=(0.367, 0.395),
        bbox=(500, 370, 635, 525),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    assert enters == 1
    assert all(e.kind != "zone_enter" for e in evs)


def test_live_distant_vehicle_id_swap_does_not_double_enter() -> None:
    tracker = ZonePresenceTracker(late_entry_bootstrap_sec=1.0)
    enters = 0
    tracker.update(
        camera_id="cam",
        track_id=17,
        zone_id="road",
        object_class="car",
        inside=False,
        at=_ts(0.0),
        point=(0.26, 0.29),
        bbox=(470, 280, 530, 330),
    )
    evs = tracker.update(
        camera_id="cam",
        track_id=17,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(1.2),
        point=(0.258, 0.312),
        bbox=(468, 286, 532, 338),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    evs = tracker.update(
        camera_id="cam",
        track_id=16,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(1.35),
        point=(0.276, 0.309),
        bbox=(500, 300, 545, 340),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    assert enters == 1
    assert all(e.kind != "zone_enter" for e in evs)


def test_boundary_flutter_id_swap_does_not_reenter() -> None:
    tracker = ZonePresenceTracker(late_entry_bootstrap_sec=1.0, exit_hysteresis_sec=0.45)
    enters = 0
    tracker.update(
        camera_id="cam",
        track_id=2,
        zone_id="road",
        object_class="car",
        inside=False,
        at=_ts(0.0),
        point=(0.24, 0.29),
        bbox=(430, 270, 500, 330),
    )
    evs = tracker.update(
        camera_id="cam",
        track_id=2,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(1.2),
        point=(0.243, 0.311),
        bbox=(428, 278, 502, 340),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    tracker.update(
        camera_id="cam",
        track_id=2,
        zone_id="road",
        object_class="truck",
        inside=False,
        at=_ts(1.5),
        point=(0.244, 0.305),
        bbox=(426, 274, 504, 336),
    )
    evs = tracker.update(
        camera_id="cam",
        track_id=9,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(2.2),
        point=(0.248, 0.309),
        bbox=(432, 280, 510, 344),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    assert enters == 1


def test_headlight_split_boxes_do_not_double_enter() -> None:
    """Night glare can split one car into two modestly overlapping boxes."""
    tracker = ZonePresenceTracker(late_entry_bootstrap_sec=1.0)
    enters = 0
    tracker.update(
        camera_id="cam",
        track_id=109,
        zone_id="road",
        object_class="car",
        inside=False,
        at=_ts(0.0),
        point=(0.27, 0.52),
        bbox=(470, 470, 575, 580),
    )
    evs = tracker.update(
        camera_id="cam",
        track_id=109,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(1.2),
        point=(0.278, 0.569),
        bbox=(484, 506, 582, 614),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    evs = tracker.update(
        camera_id="cam",
        track_id=110,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(1.2),
        point=(0.291, 0.644),
        bbox=(512, 572, 606, 696),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    assert enters == 1
    assert all(e.kind != "zone_enter" for e in evs)


def test_same_vehicle_bbox_reentry_after_leave_does_not_reenter() -> None:
    tracker = ZonePresenceTracker(late_entry_bootstrap_sec=1.0, exit_hysteresis_sec=0.45)
    enters = 0
    tracker.update(
        camera_id="cam",
        track_id=32,
        zone_id="road",
        object_class="car",
        inside=False,
        at=_ts(0.0),
        point=(0.28, 0.29),
        bbox=(512, 279, 576, 341),
    )
    evs = tracker.update(
        camera_id="cam",
        track_id=32,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(1.2),
        point=(0.283, 0.316),
        bbox=(512, 279, 576, 341),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    tracker.update(
        camera_id="cam",
        track_id=32,
        zone_id="road",
        object_class="car",
        inside=False,
        at=_ts(1.6),
        point=(0.284, 0.300),
        bbox=(514, 270, 578, 332),
    )
    tracker.update(
        camera_id="cam",
        track_id=32,
        zone_id="road",
        object_class="car",
        inside=False,
        at=_ts(2.2),
        point=(0.284, 0.298),
        bbox=(514, 268, 578, 330),
    )
    evs = tracker.update(
        camera_id="cam",
        track_id=37,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(6.2),
        point=(0.292, 0.339),
        bbox=(519, 259, 601, 366),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    assert enters == 1
    assert all(e.kind != "zone_enter" for e in evs)


def test_same_track_reacquire_after_lost_does_not_reenter() -> None:
    tracker = ZonePresenceTracker(late_entry_bootstrap_sec=1.0, lost_absorb_sec=12.0)
    enters = 0
    tracker.update(
        camera_id="cam",
        track_id=30,
        zone_id="road",
        object_class="bus",
        inside=False,
        at=_ts(0.0),
        point=(0.40, 0.50),
        bbox=(500, 400, 700, 620),
    )
    evs = tracker.update(
        camera_id="cam",
        track_id=30,
        zone_id="road",
        object_class="bus",
        inside=True,
        at=_ts(1.2),
        point=(0.41, 0.55),
        bbox=(510, 420, 710, 640),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    closed = tracker.expire_stale(camera_id="cam", now=_ts(7.0), max_gap_sec=5.0)
    assert closed and closed[0][2].kind == "track_lost"
    evs = tracker.update(
        camera_id="cam",
        track_id=30,
        zone_id="road",
        object_class="bus",
        inside=True,
        at=_ts(8.0),
        point=(0.42, 0.58),
        bbox=(520, 440, 720, 660),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    assert enters == 1
    assert all(e.kind != "zone_enter" for e in evs)


def test_live_split_box_then_full_box_does_not_triple_enter() -> None:
    """Seattle night: one car entered, a shifted fragment ID followed, then the full box returned."""
    tracker = ZonePresenceTracker(late_entry_bootstrap_sec=1.0)
    enters = 0
    box_full = (880.5, 575.0, 1039.4, 701.8)
    box_fragment = (812.2, 496.4, 947.7, 601.1)
    box_return = (871.2, 598.2, 1055.8, 732.0)
    tracker.update(
        camera_id="cam",
        track_id=1,
        zone_id="road",
        object_class="car",
        inside=False,
        at=_ts(-2.0),
        point=(0.10, 0.10),
        bbox=(10, 10, 20, 20),
    )
    tracker.update(
        camera_id="cam",
        track_id=46,
        zone_id="road",
        object_class="car",
        inside=False,
        at=_ts(0.0),
        point=(0.50, 0.62),
        bbox=box_full,
    )
    # First ID stays live while the fragment appears 0.22s later.
    for step in range(6):
        evs = tracker.update(
            camera_id="cam",
            track_id=46,
            zone_id="road",
            object_class="car",
            inside=True,
            at=_ts(0.04 * step),
            point=(0.504, 0.659),
            bbox=box_full,
        )
        enters += sum(1 for e in evs if e.kind == "zone_enter")
    tracker.update(
        camera_id="cam",
        track_id=47,
        zone_id="road",
        object_class="car",
        inside=False,
        at=_ts(0.10),
        point=(0.458, 0.557),
        bbox=box_fragment,
    )
    evs = tracker.update(
        camera_id="cam",
        track_id=47,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(0.22),
        point=(0.458, 0.557),
        bbox=box_fragment,
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    # Fragment remains the live box; the full vehicle box comes back 3.4s later.
    for step in range(1, 9):
        tracker.update(
            camera_id="cam",
            track_id=47,
            zone_id="road",
            object_class="car",
            inside=True,
            at=_ts(0.22 + 0.4 * step),
            point=(0.458, 0.557),
            bbox=box_fragment,
        )
    tracker.update(
        camera_id="cam",
        track_id=50,
        zone_id="road",
        object_class="car",
        inside=False,
        at=_ts(3.40),
        point=(0.504, 0.684),
        bbox=box_return,
    )
    evs = tracker.update(
        camera_id="cam",
        track_id=50,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(3.60),
        point=(0.504, 0.684),
        bbox=box_return,
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    assert enters == 1


def test_two_nearby_cars_with_separate_boxes_both_enter() -> None:
    tracker = ZonePresenceTracker(late_entry_bootstrap_sec=1.0)
    enters = 0
    tracker.update(
        camera_id="cam",
        track_id=1,
        zone_id="road",
        object_class="car",
        inside=False,
        at=_ts(0.0),
        point=(0.30, 0.40),
        bbox=(400, 300, 500, 420),
    )
    evs = tracker.update(
        camera_id="cam",
        track_id=1,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(1.2),
        point=(0.31, 0.46),
        bbox=(405, 340, 505, 460),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    tracker.update(
        camera_id="cam",
        track_id=2,
        zone_id="road",
        object_class="car",
        inside=False,
        at=_ts(1.25),
        point=(0.42, 0.41),
        bbox=(560, 310, 660, 430),
    )
    evs = tracker.update(
        camera_id="cam",
        track_id=2,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(1.3),
        point=(0.43, 0.47),
        bbox=(565, 350, 665, 470),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    assert enters == 2


def test_second_vehicle_away_from_stale_session_still_enters() -> None:
    tracker = ZonePresenceTracker(late_entry_bootstrap_sec=1.0)
    enters = 0
    tracker.update(
        camera_id="cam",
        track_id=1,
        zone_id="road",
        object_class="car",
        inside=False,
        at=_ts(0.0),
        point=(0.20, 0.20),
    )
    evs = tracker.update(
        camera_id="cam",
        track_id=1,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(1.2),
        point=(0.30, 0.40),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    evs = tracker.update(
        camera_id="cam",
        track_id=2,
        zone_id="road",
        object_class="car",
        inside=True,
        at=_ts(4.0),
        point=(0.58, 0.62),
    )
    enters += sum(1 for e in evs if e.kind == "zone_enter")
    assert enters == 2


def test_two_live_neighbors_both_enter() -> None:
    """Two people updating in the same zone must each get appeared_inside."""
    tracker = ZonePresenceTracker()
    appeared = 0
    # Both tracks keep receiving frames — neither is stale.
    seq = [
        (1, 0.0, (0.48, 0.55)),
        (1, 0.1, (0.48, 0.55)),
        (2, 0.12, (0.50, 0.56)),  # nearby but live neighbor
        (1, 0.2, (0.49, 0.55)),
        (2, 0.22, (0.51, 0.56)),
    ]
    for tid, t, pt in seq:
        evs = tracker.update(
            camera_id="cam",
            track_id=tid,
            zone_id="plaza",
            object_class="person",
            inside=True,
            at=_ts(t),
            point=pt,
        )
        appeared += sum(1 for e in evs if e.kind == "appeared_inside")
    assert appeared == 2


def test_zone_exit_fires_once() -> None:
    tracker = ZonePresenceTracker()
    exits = 0
    for inside, t in [(True, 0), (True, 1), (False, 2), (False, 2.6), (False, 3)]:
        evs = tracker.update(
            camera_id="cam",
            track_id=2,
            zone_id="parking",
            object_class="car",
            inside=inside,
            at=_ts(t),
        )
        exits += sum(1 for e in evs if e.kind == "zone_exit")
    assert exits == 1


def test_line_crossing_a_to_b_once() -> None:
    # Horizontal line y=0.5 from (0.2,0.5) to (0.8,0.5)
    # side = (b-a)×(p-a); for left→right segment, y below line is positive.
    lt = LineCrossingTracker(min_cross_interval_sec=0.1)
    points = [[0.2, 0.5], [0.8, 0.5]]
    crosses = []
    # Move from below (positive) to above (negative) ⇒ a_to_b
    for y, t in [(0.8, 0.0), (0.7, 0.2), (0.3, 0.4), (0.2, 0.6)]:
        cross = lt.update(
            camera_id="cam",
            track_id=3,
            line_id="gate",
            points=points,
            point=(0.5, y),
            at=_ts(t),
        )
        if cross:
            crosses.append(cross.direction)
    assert crosses == ["a_to_b"]


def test_line_jitter_no_spam() -> None:
    lt = LineCrossingTracker(min_cross_interval_sec=0.5)
    points = [[0.0, 0.5], [1.0, 0.5]]
    # Oscillate near the line within hysteresis
    n = 0
    for i, y in enumerate([0.501, 0.499, 0.502, 0.498, 0.501]):
        cross = lt.update(
            camera_id="cam",
            track_id=9,
            line_id="gate",
            points=points,
            point=(0.5, y),
            at=_ts(i * 0.05),
        )
        if cross:
            n += 1
    assert n == 0


def test_direction_matches() -> None:
    assert direction_matches("a_to_b", "a_to_b")
    assert direction_matches("a_to_b", "any")
    assert not direction_matches("a_to_b", "b_to_a")
    assert crossing_direction(0.1, -0.1) == "a_to_b"
    assert crossing_direction(-0.1, 0.1) == "b_to_a"
    # point below horizontal line a→b (left-to-right) is positive side
    assert line_side((0.5, 0.8), (0.0, 0.5), (1.0, 0.5)) > 0


def test_dwell_fires_once_at_threshold() -> None:
    tracker = ZonePresenceTracker()
    dwells = []
    for t in range(12):
        evs = tracker.update(
            camera_id="cam",
            track_id=4,
            zone_id="entrance",
            object_class="person",
            inside=True,
            at=_ts(float(t)),
            dwell_threshold_sec=5.0,
        )
        dwells.extend(e for e in evs if e.kind == "dwell_threshold_reached")
    assert len(dwells) == 1
    assert dwells[0].duration_seconds >= 5.0


def test_dwell_resets_on_reentry() -> None:
    tracker = ZonePresenceTracker()
    dwells = 0
    # first stay 0-6 → fire at 5
    for t in range(7):
        evs = tracker.update(
            camera_id="cam",
            track_id=5,
            zone_id="z",
            object_class="person",
            inside=True,
            at=_ts(float(t)),
            dwell_threshold_sec=5.0,
        )
        dwells += sum(1 for e in evs if e.kind == "dwell_threshold_reached")
    # exit (must stay outside longer than hysteresis)
    tracker.update(
        camera_id="cam",
        track_id=5,
        zone_id="z",
        object_class="person",
        inside=False,
        at=_ts(7),
        dwell_threshold_sec=5.0,
    )
    tracker.update(
        camera_id="cam",
        track_id=5,
        zone_id="z",
        object_class="person",
        inside=False,
        at=_ts(7.6),
        dwell_threshold_sec=5.0,
    )
    # re-enter and dwell again
    for t in range(8, 15):
        evs = tracker.update(
            camera_id="cam",
            track_id=5,
            zone_id="z",
            object_class="person",
            inside=True,
            at=_ts(float(t)),
            dwell_threshold_sec=5.0,
        )
        dwells += sum(1 for e in evs if e.kind == "dwell_threshold_reached")
    assert dwells == 2


def test_unique_object_counting() -> None:
    store = CounterStore()
    at = _ts(0)
    count = 0
    for tid in [1, 1, 1, 2, 2, 3, 3, 3, 4, 5]:
        count, _ = store.observe(
            key="k",
            track_id=tid,
            at=at,
            window_seconds=None,
            operator="gte",
            threshold=5,
        )
    assert count == 5


def test_threshold_edge_fires_once() -> None:
    store = CounterStore()
    fires = 0
    for tid in range(1, 7):
        _c, fire = store.observe(
            key="thr",
            track_id=tid,
            at=_ts(float(tid)),
            window_seconds=None,
            operator="gte",
            threshold=5,
        )
        if fire:
            fires += 1
    assert fires == 1
    assert compare_threshold(5, "gte", 5)
    assert compare_threshold(6, "gt", 5)
    assert not compare_threshold(4, "gte", 5)


def test_aggregation_window_expiry() -> None:
    store = CounterStore()
    for tid in range(1, 4):
        store.observe(
            key="win",
            track_id=tid,
            at=_ts(float(tid)),
            window_seconds=10,
            operator="gte",
            threshold=5,
        )
    # far later — old tracks expire
    count, _ = store.observe(
        key="win",
        track_id=99,
        at=_ts(100),
        window_seconds=10,
        operator="gte",
        threshold=5,
    )
    assert count == 1


def _rule(trigger: str, **cond) -> RuleSnapshot:
    conditions = {
        "object_classes": ["person"],
        "camera_id": "cam",
        "trigger": trigger,
        **cond,
    }
    return RuleSnapshot(
        id="r1",
        name="test",
        enabled=True,
        conditions=conditions,
        actions=[{"type": "create_event"}],
        cooldown_seconds=0,
    )


def _ctx(**kwargs) -> DetectionContext:
    base = {
        "camera_id": "cam",
        "object_class": "person",
        "track_id": 1,
        "confidence": 0.9,
        "timestamp": _ts(1),
        "active_zone_ids": frozenset(),
        "zone_durations": {},
        "camera_enabled": True,
        "enabled_zone_ids": frozenset({"z1"}),
        "zone_names": {"z1": "המחסן"},
        "line_names": {"gate": "שער הכניסה"},
        "spatial_events": (),
    }
    base.update(kwargs)
    return DetectionContext(**base)


def test_rule_zone_enter_hebrew() -> None:
    ev = SpatialEvent(
        kind="zone_enter",
        camera_id="cam",
        track_id=1,
        object_class="person",
        confidence=0.9,
        timestamp=_ts(1),
        zone_id="z1",
        occurrence_id="enter:1",
    )
    match = evaluate_rule(_rule("zone_enter", zone_id="z1"), _ctx(spatial_events=(ev,)))
    assert match is not None
    assert match.message_he == "אדם נכנס לאזור המחסן"
    assert match.spatial_event == "zone_enter"


def test_zone_enter_ignores_global_cooldown_for_sibling_tracks() -> None:
    """Regression: cooldown must not suppress other tracks' zone_enter events.

    Video Lab job vjob_2e79da4426d6 had enter_count=7 but only 1 event because the
    wizard default cooldown (30s) blocked every enter after the first.
    """
    rule = RuleSnapshot(
        id="r_enter",
        name="moto enter",
        enabled=True,
        conditions={
            "object_classes": ["motorcycle"],
            "camera_id": "cam",
            "zone_id": "z1",
            "trigger": "zone_enter",
        },
        actions=[{"type": "create_event"}],
        cooldown_seconds=30,
        last_triggered_at=_ts(1.0),
    )
    matches = []
    for tid, t in [(4, 1.0), (5, 1.7), (6, 2.2)]:
        ev = SpatialEvent(
            kind="zone_enter",
            camera_id="cam",
            track_id=tid,
            object_class="motorcycle",
            confidence=0.56,
            timestamp=_ts(t),
            zone_id="z1",
            occurrence_id=f"enter:cam:{tid}:z1:{_ts(t).isoformat()}",
        )
        m = evaluate_rule(
            rule,
            _ctx(
                object_class="motorcycle",
                track_id=tid,
                timestamp=_ts(t),
                spatial_events=(ev,),
            ),
        )
        if m is not None:
            matches.append(m)
            # Pipeline updates last_triggered after each fire — simulate that.
            rule = RuleSnapshot(
                id=rule.id,
                name=rule.name,
                enabled=rule.enabled,
                conditions=rule.conditions,
                actions=rule.actions,
                cooldown_seconds=rule.cooldown_seconds,
                last_triggered_at=_ts(t),
            )
    assert len(matches) == 3
    assert {m.dedupe_key for m in matches} == {
        f"r_enter:enter:cam:{tid}:z1:{_ts(t).isoformat()}" for tid, t in [(4, 1.0), (5, 1.7), (6, 2.2)]
    }


def test_rule_line_cross_direction() -> None:
    ev = SpatialEvent(
        kind="line_cross",
        camera_id="cam",
        track_id=1,
        object_class="truck",
        confidence=0.9,
        timestamp=_ts(1),
        line_id="gate",
        direction="a_to_b",
        occurrence_id="cross:1",
    )
    ctx = _ctx(object_class="truck", spatial_events=(ev,))
    rule_ok = _rule("line_cross", line_id="gate", direction="a_to_b", object_classes=["truck"])
    rule_bad = _rule("line_cross", line_id="gate", direction="b_to_a", object_classes=["truck"])
    assert evaluate_rule(rule_ok, ctx) is not None
    assert evaluate_rule(rule_bad, ctx) is None


def test_rule_count_threshold_once() -> None:
    rule = _rule(
        "count_threshold",
        zone_id="z1",
        threshold=5,
        operator="gte",
        aggregation_window_seconds=600,
    )
    key = "cnt|r1|cam|z1||person|any"
    fire_ctx = _ctx(
        threshold_fires={
            key: {"count": 5, "threshold": 5, "operator": "gte", "window_seconds": 600}
        }
    )
    match = evaluate_rule(rule, fire_ctx)
    assert match is not None
    assert match.count == 5
    # no fire payload → no match
    assert evaluate_rule(rule, _ctx()) is None


def test_dedupe_keys_differ_for_reentry() -> None:
    rule = _rule("zone_enter", zone_id="z1")
    e1 = SpatialEvent(
        kind="zone_enter",
        camera_id="cam",
        track_id=1,
        object_class="person",
        confidence=0.9,
        timestamp=_ts(1),
        zone_id="z1",
        occurrence_id="enter:a",
    )
    e2 = SpatialEvent(
        kind="zone_enter",
        camera_id="cam",
        track_id=1,
        object_class="person",
        confidence=0.9,
        timestamp=_ts(10),
        zone_id="z1",
        occurrence_id="enter:b",
    )
    m1 = evaluate_rule(rule, _ctx(spatial_events=(e1,)))
    m2 = evaluate_rule(rule, _ctx(timestamp=_ts(10), spatial_events=(e2,)))
    assert m1 and m2
    assert m1.dedupe_key != m2.dedupe_key


def test_legacy_presence_still_works() -> None:
    rule = RuleSnapshot(
        id="legacy",
        name="presence",
        enabled=True,
        conditions={
            "object_classes": ["person"],
            "camera_id": "cam",
            "zone_id": "z1",
            "min_duration_seconds": 30,
        },
        actions=[{"type": "create_event"}],
        cooldown_seconds=0,
    )
    match = evaluate_rule(
        rule,
        _ctx(
            active_zone_ids=frozenset({"z1"}),
            zone_durations={"z1": 35.0},
        ),
    )
    assert match is not None
    assert match.spatial_event == "zone_presence"


def test_evaluate_rules_no_duplicate_spam_same_frame() -> None:
    ev = SpatialEvent(
        kind="zone_enter",
        camera_id="cam",
        track_id=1,
        object_class="person",
        confidence=0.9,
        timestamp=_ts(1),
        zone_id="z1",
        occurrence_id="enter:1",
    )
    rule = _rule("zone_enter", zone_id="z1")
    matches = evaluate_rules([rule, rule], _ctx(spatial_events=(ev,)))
    # two identical rule snapshots → two matches at engine level; pipeline dedupes by key
    assert len(matches) == 2
    assert matches[0].dedupe_key == matches[1].dedupe_key
