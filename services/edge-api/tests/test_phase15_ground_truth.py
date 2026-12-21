"""Phase 1.5 ground-truth matrix — synthetic detections isolate rule logic.

Expected results are defined before asserting against the product pipeline.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from detection_contract import build_detection

from app.adapters.db import get_session_factory
from app.adapters.models import Camera, Event, Line, Rule, Zone
from app.domain.pipeline.detection_pipeline import DetectionPipeline
from app.domain.rules.tracker import ZonePresenceTracker
from app.domain.spatial.line_tracker import LineCrossingTracker
from app.domain.video_lab.service import parse_test_start_unix
from app.domain.zones.geometry import bbox_bottom_center, detection_in_zone, normalize_point

BASE = 1_700_000_000.0
FRAME = [1000, 1000]
# Zone covering normalized x 0.4–0.8, y 0.4–0.8
ZONE_POLY = [[0.4, 0.4], [0.8, 0.4], [0.8, 0.8], [0.4, 0.8]]
# Inside: bottom-center at (500, 600) → (0.5, 0.6)
BBOX_IN = [400, 400, 600, 600]
# Outside: bottom-center at (100, 100) → (0.1, 0.1)
BBOX_OUT = [50, 50, 150, 100]
# Horizontal counting line
LINE_PTS = [[0.2, 0.5], [0.8, 0.5]]


def _det(
    *,
    camera_id: str,
    track_id: int,
    t_sec: float,
    bbox: list[float],
    object_class: str = "person",
    confidence: float = 0.9,
) -> dict[str, Any]:
    return build_detection(
        camera_id=camera_id,
        class_name=object_class,
        confidence=confidence,
        bbox=bbox,
        frame_size=FRAME,
        track_id=track_id,
        timestamp=BASE + t_sec,
        video_timestamp_sec=t_sec,
        source="development_video",
    )


def _ts(sec: float) -> datetime:
    return datetime.fromtimestamp(BASE + sec, tz=UTC)


@pytest.fixture
async def gt_factory(client: AsyncClient):
    """Depends on client so the test DB / lifespan is initialized."""
    _ = client
    return get_session_factory()


async def _seed_zone_cam(
    factory,
    *,
    cam_id: str,
    zone_id: str | None = None,
    rules: list[dict[str, Any]],
    line: dict[str, Any] | None = None,
) -> None:
    zone_id = zone_id or f"z_{cam_id}"
    async with factory() as session:
        session.add(Camera(id=cam_id, name=cam_id, enabled=True, status="online"))
        session.add(
            Zone(
                id=zone_id,
                camera_id=cam_id,
                name="אזור בדיקה",
                kind="polygon",
                points_json=ZONE_POLY,
                enabled=True,
            )
        )
        if line:
            session.add(
                Line(
                    id=line["id"],
                    camera_id=cam_id,
                    name=line.get("name", "קו"),
                    points_json=line.get("points", LINE_PTS),
                    direction=line.get("direction", "any"),
                    enabled=True,
                )
            )
        for i, r in enumerate(rules):
            cond = dict(r["conditions"])
            if cond.get("zone_id") == "z_gt":
                cond["zone_id"] = zone_id
            session.add(
                Rule(
                    id=r.get("id", f"rule_{cam_id}_{i}"),
                    name=r.get("name", f"rule_{i}"),
                    enabled=r.get("enabled", True),
                    conditions_json=cond,
                    actions_json=r.get("actions", [{"type": "create_event"}]),
                    cooldown_seconds=int(r.get("cooldown_seconds", 0)),
                )
            )
        await session.commit()


def _pipe(factory) -> DetectionPipeline:
    return DetectionPipeline(
        factory,
        tracker=ZonePresenceTracker(),
        line_tracker=LineCrossingTracker(min_cross_interval_sec=0.05),
    )


# --- Geometry contract -------------------------------------------------------


def test_zone_membership_uses_bbox_bottom_center() -> None:
    assert detection_in_zone(BBOX_IN, FRAME, ZONE_POLY) is True
    assert detection_in_zone(BBOX_OUT, FRAME, ZONE_POLY) is False
    bc = bbox_bottom_center(BBOX_IN)
    assert normalize_point(bc, FRAME) == pytest.approx((0.5, 0.6))


def test_parse_test_start_unix_drives_base() -> None:
    assert parse_test_start_unix(None) is None
    ts = parse_test_start_unix("2026-10-05T10:00:00+00:00")
    assert ts == datetime(2026, 10, 5, 10, 0, 0, tzinfo=UTC).timestamp()


# --- Scenario matrix ---------------------------------------------------------


@pytest.mark.asyncio
async def test_s01_person_enters_restricted_zone(gt_factory) -> None:
    """Expected: 1 zone_enter event near video t=1.0s."""
    cam = "cam_gt_s01"
    await _seed_zone_cam(
        gt_factory,
        cam_id=cam,
        rules=[
            {
                "id": "r_enter",
                "conditions": {
                    "trigger": "zone_enter",
                    "object_classes": ["person"],
                    "camera_id": cam,
                    "zone_id": "z_gt",
                },
            }
        ],
    )
    dets = [
        _det(camera_id=cam, track_id=1, t_sec=0.0, bbox=BBOX_OUT),
        _det(camera_id=cam, track_id=1, t_sec=1.0, bbox=BBOX_IN),
        _det(camera_id=cam, track_id=1, t_sec=2.0, bbox=BBOX_IN),
    ]
    ids = await _pipe(gt_factory).handle_batch(
        dets, once_per_track=True, metrics_scope="video_lab", analysis_run_id="s01", finalize=True
    )
    async with gt_factory() as session:
        rows = (await session.execute(select(Event).where(Event.id.in_(ids)))).scalars().all()
    assert len(rows) == 1
    assert rows[0].type == "zone_enter"
    assert rows[0].payload_json.get("video_timestamp_sec") == pytest.approx(1.0)


@pytest.mark.asyncio
async def test_s02_person_passes_outside_zone(gt_factory) -> None:
    """Expected: 0 events."""
    cam = "cam_gt_s02"
    await _seed_zone_cam(
        gt_factory,
        cam_id=cam,
        rules=[
            {
                "conditions": {
                    "trigger": "zone_enter",
                    "object_classes": ["person"],
                    "camera_id": cam,
                    "zone_id": "z_gt",
                }
            }
        ],
    )
    dets = [_det(camera_id=cam, track_id=1, t_sec=t, bbox=BBOX_OUT) for t in (0.0, 1.0, 2.0)]
    ids = await _pipe(gt_factory).handle_batch(
        dets, once_per_track=True, metrics_scope="video_lab", analysis_run_id="s02", finalize=True
    )
    assert ids == []


@pytest.mark.asyncio
async def test_s03_dwell_reaches_threshold(gt_factory) -> None:
    """Enter at t=0; dwell=10s → event around t=10."""
    cam = "cam_gt_s03"
    await _seed_zone_cam(
        gt_factory,
        cam_id=cam,
        rules=[
            {
                "conditions": {
                    "trigger": "dwell",
                    "object_classes": ["person"],
                    "camera_id": cam,
                    "zone_id": "z_gt",
                    "min_duration_seconds": 10,
                }
            }
        ],
    )
    dets = [_det(camera_id=cam, track_id=1, t_sec=float(t), bbox=BBOX_IN) for t in range(0, 12)]
    ids = await _pipe(gt_factory).handle_batch(
        dets, once_per_track=True, metrics_scope="video_lab", analysis_run_id="s03", finalize=True
    )
    async with gt_factory() as session:
        rows = (await session.execute(select(Event).where(Event.id.in_(ids)))).scalars().all()
    assert len(rows) == 1
    assert rows[0].type == "dwell"
    assert rows[0].payload_json.get("video_timestamp_sec") == pytest.approx(10.0, abs=0.5)


@pytest.mark.asyncio
async def test_s04_leave_before_dwell_threshold(gt_factory) -> None:
    """Inside 0–5s then outside — dwell 10s must NOT fire."""
    cam = "cam_gt_s04"
    await _seed_zone_cam(
        gt_factory,
        cam_id=cam,
        rules=[
            {
                "conditions": {
                    "trigger": "dwell",
                    "object_classes": ["person"],
                    "camera_id": cam,
                    "zone_id": "z_gt",
                    "min_duration_seconds": 10,
                }
            }
        ],
    )
    dets = [_det(camera_id=cam, track_id=1, t_sec=float(t), bbox=BBOX_IN) for t in range(0, 6)]
    dets += [_det(camera_id=cam, track_id=1, t_sec=float(t), bbox=BBOX_OUT) for t in range(6, 9)]
    ids = await _pipe(gt_factory).handle_batch(
        dets, once_per_track=True, metrics_scope="video_lab", analysis_run_id="s04", finalize=True
    )
    async with gt_factory() as session:
        rows = (await session.execute(select(Event).where(Event.id.in_(ids)))).scalars().all()
    assert not any(r.type == "dwell" for r in rows)


@pytest.mark.asyncio
async def test_s05_zone_exit_on_leave(gt_factory) -> None:
    cam = "cam_gt_s05"
    await _seed_zone_cam(
        gt_factory,
        cam_id=cam,
        rules=[
            {
                "conditions": {
                    "trigger": "zone_exit",
                    "object_classes": ["person"],
                    "camera_id": cam,
                    "zone_id": "z_gt",
                }
            }
        ],
    )
    dets = [
        _det(camera_id=cam, track_id=1, t_sec=0.0, bbox=BBOX_IN),
        _det(camera_id=cam, track_id=1, t_sec=1.0, bbox=BBOX_IN),
        _det(camera_id=cam, track_id=1, t_sec=2.0, bbox=BBOX_OUT),
        # Exit hysteresis (~0.45s) — confirm continuous outside
        _det(camera_id=cam, track_id=1, t_sec=2.6, bbox=BBOX_OUT),
    ]
    ids = await _pipe(gt_factory).handle_batch(
        dets, once_per_track=True, metrics_scope="video_lab", analysis_run_id="s05", finalize=True
    )
    async with gt_factory() as session:
        rows = (await session.execute(select(Event).where(Event.id.in_(ids)))).scalars().all()
    assert len(rows) == 1
    assert rows[0].type == "zone_exit"
    assert rows[0].payload_json.get("video_timestamp_sec") == pytest.approx(2.6, abs=0.15)


@pytest.mark.asyncio
async def test_s05b_end_of_stream_does_not_fake_physical_exit(gt_factory) -> None:
    """Phase 1.6: object still inside at EOF → no physical zone_exit alert by default."""
    cam = "cam_gt_s05b"
    await _seed_zone_cam(
        gt_factory,
        cam_id=cam,
        rules=[
            {
                "conditions": {
                    "trigger": "zone_exit",
                    "object_classes": ["person"],
                    "camera_id": cam,
                    "zone_id": "z_gt",
                }
            }
        ],
    )
    dets = [_det(camera_id=cam, track_id=1, t_sec=float(t), bbox=BBOX_IN) for t in range(0, 5)]
    ids = await _pipe(gt_factory).handle_batch(
        dets,
        once_per_track=True,
        metrics_scope="video_lab",
        analysis_run_id="s05b",
        finalize=True,
        emit_exit_rules=False,
    )
    # No zone_exit product events from EOF finalize
    if ids:
        async with gt_factory() as session:
            rows = (await session.execute(select(Event).where(Event.id.in_(ids)))).scalars().all()
            assert not any(r.type == "zone_exit" for r in rows)
    else:
        assert ids == []


@pytest.mark.asyncio
async def test_s05c_emit_exit_rules_opt_in_still_works(gt_factory) -> None:
    """QA opt-in: emit_exit_rules=True creates zone_exit only after confirmed outside.

    Phase 3.3.5A: finalize without an outside observation emits track_lost, not
    zone_exit — so a zone_exit rule must not fire on end-of-stream alone.
    """
    cam = "cam_gt_s05c"
    await _seed_zone_cam(
        gt_factory,
        cam_id=cam,
        rules=[
            {
                "conditions": {
                    "trigger": "zone_exit",
                    "object_classes": ["person"],
                    "camera_id": cam,
                    "zone_id": "z_gt",
                }
            }
        ],
    )
    # Always inside then finalize → track_lost, no zone_exit product event.
    dets = [_det(camera_id=cam, track_id=1, t_sec=float(t), bbox=BBOX_IN) for t in range(0, 5)]
    ids = await _pipe(gt_factory).handle_batch(
        dets,
        once_per_track=True,
        metrics_scope="video_lab",
        analysis_run_id="s05c",
        finalize=True,
        emit_exit_rules=True,
    )
    async with gt_factory() as session:
        rows = (await session.execute(select(Event).where(Event.id.in_(ids)))).scalars().all()
    assert rows == []

    # Confirmed outside → inside→outside with hysteresis → zone_exit still works.
    cam2 = "cam_gt_s05c2"
    await _seed_zone_cam(
        gt_factory,
        cam_id=cam2,
        zone_id="z_gt2",
        rules=[
            {
                "conditions": {
                    "trigger": "zone_exit",
                    "object_classes": ["person"],
                    "camera_id": cam2,
                    "zone_id": "z_gt2",
                }
            }
        ],
    )
    dets2 = [
        *[_det(camera_id=cam2, track_id=1, t_sec=float(t), bbox=BBOX_IN) for t in range(0, 3)],
        _det(camera_id=cam2, track_id=1, t_sec=3.0, bbox=BBOX_OUT),
        _det(camera_id=cam2, track_id=1, t_sec=3.6, bbox=BBOX_OUT),
    ]
    ids2 = await _pipe(gt_factory).handle_batch(
        dets2,
        once_per_track=True,
        metrics_scope="video_lab",
        analysis_run_id="s05c2",
        finalize=False,
        emit_exit_rules=True,
    )
    async with gt_factory() as session:
        rows2 = (await session.execute(select(Event).where(Event.id.in_(ids2)))).scalars().all()
    assert any(r.type == "zone_exit" for r in rows2)


@pytest.mark.asyncio
async def test_s05c_late_detected_sibling_still_enters(gt_factory) -> None:
    """Two vehicles enter; the second is first confirmed already inside."""
    cam = "cam_gt_s05c_late"
    await _seed_zone_cam(
        gt_factory,
        cam_id=cam,
        rules=[
            {
                "conditions": {
                    "trigger": "zone_enter",
                    "object_classes": ["car"],
                    "camera_id": cam,
                    "zone_id": "z_gt",
                }
            }
        ],
    )
    dets = [
        _det(camera_id=cam, track_id=1, t_sec=0.0, bbox=BBOX_OUT, object_class="car"),
        _det(camera_id=cam, track_id=1, t_sec=1.2, bbox=BBOX_IN, object_class="car"),
        _det(
            camera_id=cam,
            track_id=2,
            t_sec=1.3,
            bbox=[650, 600, 750, 700],
            object_class="car",
        ),
    ]
    ids = await _pipe(gt_factory).handle_batch(
        dets, once_per_track=False, metrics_scope="video_lab", analysis_run_id="s05c_late", finalize=True
    )
    async with gt_factory() as session:
        rows = (await session.execute(select(Event).where(Event.id.in_(ids)))).scalars().all()
    assert len(rows) == 2
    assert all(r.type == "zone_enter" for r in rows)
    assert {r.track_id for r in rows} == {1, 2}


@pytest.mark.asyncio
async def test_s06_exit_and_reenter(gt_factory) -> None:
    """Expected: 2 zone_enter events for same track."""
    cam = "cam_gt_s06"
    await _seed_zone_cam(
        gt_factory,
        cam_id=cam,
        rules=[
            {
                "conditions": {
                    "trigger": "zone_enter",
                    "object_classes": ["person"],
                    "camera_id": cam,
                    "zone_id": "z_gt",
                }
            }
        ],
    )
    sequence = [
        (0.0, BBOX_OUT),
        (1.0, BBOX_IN),
        (2.0, BBOX_OUT),
        (2.6, BBOX_OUT),  # past exit hysteresis
        (3.5, BBOX_IN),
    ]
    dets = [_det(camera_id=cam, track_id=1, t_sec=t, bbox=bb) for t, bb in sequence]
    ids = await _pipe(gt_factory).handle_batch(
        dets, once_per_track=True, metrics_scope="video_lab", analysis_run_id="s06", finalize=True
    )
    async with gt_factory() as session:
        rows = (await session.execute(select(Event).where(Event.id.in_(ids)))).scalars().all()
    assert len(rows) == 2
    assert all(r.type == "zone_enter" for r in rows)


@pytest.mark.asyncio
async def test_s07_vehicle_in_person_only_zone(gt_factory) -> None:
    """Car enters person-only zone → 0 events."""
    cam = "cam_gt_s07"
    await _seed_zone_cam(
        gt_factory,
        cam_id=cam,
        rules=[
            {
                "conditions": {
                    "trigger": "zone_enter",
                    "object_classes": ["person"],
                    "camera_id": cam,
                    "zone_id": "z_gt",
                }
            }
        ],
    )
    dets = [
        _det(camera_id=cam, track_id=9, t_sec=0.0, bbox=BBOX_OUT, object_class="car"),
        _det(camera_id=cam, track_id=9, t_sec=1.0, bbox=BBOX_IN, object_class="car"),
    ]
    ids = await _pipe(gt_factory).handle_batch(
        dets, once_per_track=True, metrics_scope="video_lab", analysis_run_id="s07", finalize=True
    )
    assert ids == []


@pytest.mark.asyncio
async def test_s08_multiple_independent_objects(gt_factory) -> None:
    cam = "cam_gt_s08"
    await _seed_zone_cam(
        gt_factory,
        cam_id=cam,
        rules=[
            {
                "conditions": {
                    "trigger": "zone_enter",
                    "object_classes": ["person"],
                    "camera_id": cam,
                    "zone_id": "z_gt",
                }
            }
        ],
    )
    # Distinct in-zone bboxes — identical points would look like one fragmented track.
    in_boxes = {
        1: [400, 400, 500, 500],  # bottom-center ~ (0.45, 0.50)
        2: [520, 520, 620, 620],  # ~ (0.57, 0.62)
        3: [650, 600, 750, 700],  # ~ (0.70, 0.70)
    }
    dets = []
    for tid in (1, 2, 3):
        dets.append(_det(camera_id=cam, track_id=tid, t_sec=0.0, bbox=BBOX_OUT))
        dets.append(
            _det(camera_id=cam, track_id=tid, t_sec=1.0 + tid * 0.01, bbox=in_boxes[tid])
        )
    ids = await _pipe(gt_factory).handle_batch(
        dets, once_per_track=True, metrics_scope="video_lab", analysis_run_id="s08", finalize=True
    )
    assert len(ids) == 3


@pytest.mark.asyncio
async def test_s09_s10_line_cross_directions(gt_factory) -> None:
    cam = "cam_gt_s09"
    await _seed_zone_cam(
        gt_factory,
        cam_id=cam,
        rules=[
            {
                "id": "r_a2b",
                "conditions": {
                    "trigger": "line_cross",
                    "object_classes": ["car"],
                    "camera_id": cam,
                    "line_id": "ln_gt",
                    "direction": "a_to_b",
                },
            },
            {
                "id": "r_b2a",
                "conditions": {
                    "trigger": "line_cross",
                    "object_classes": ["car"],
                    "camera_id": cam,
                    "line_id": "ln_gt",
                    "direction": "b_to_a",
                },
            },
        ],
        line={"id": "ln_gt"},
    )
    # a_to_b: below (y=0.8) → above (y=0.2); bbox bottom-center y drives point
    # point = bottom-center normalized. For frame 1000x1000:
    # y=800 → 0.8, y=200 → 0.2
    dets = [
        _det(camera_id=cam, track_id=1, t_sec=0.0, bbox=[450, 700, 550, 800], object_class="car"),
        _det(camera_id=cam, track_id=1, t_sec=0.5, bbox=[450, 100, 550, 200], object_class="car"),
        # opposite: above → below
        _det(camera_id=cam, track_id=2, t_sec=2.0, bbox=[450, 100, 550, 200], object_class="car"),
        _det(camera_id=cam, track_id=2, t_sec=2.5, bbox=[450, 700, 550, 800], object_class="car"),
    ]
    ids = await _pipe(gt_factory).handle_batch(
        dets, once_per_track=True, metrics_scope="video_lab", analysis_run_id="s09", finalize=True
    )
    async with gt_factory() as session:
        rows = (await session.execute(select(Event).where(Event.id.in_(ids)))).scalars().all()
    by_rule = {r.rule_id: r for r in rows}
    assert "r_a2b" in by_rule
    assert "r_b2a" in by_rule
    assert by_rule["r_a2b"].payload_json.get("direction") == "a_to_b"
    assert by_rule["r_b2a"].payload_json.get("direction") == "b_to_a"


@pytest.mark.asyncio
async def test_s11_outside_schedule(gt_factory) -> None:
    """BASE is 2023-11-14 ~22:13 UTC → Jerusalem night; schedule 08–18 must reject."""
    cam = "cam_gt_s11"
    await _seed_zone_cam(
        gt_factory,
        cam_id=cam,
        rules=[
            {
                "conditions": {
                    "trigger": "zone_enter",
                    "object_classes": ["person"],
                    "camera_id": cam,
                    "zone_id": "z_gt",
                    "schedule": {"from": "08:00", "to": "18:00"},
                }
            }
        ],
    )
    # Use noon UTC on a weekday → Jerusalem afternoon — INSIDE schedule first
    noon_base = datetime(2026, 10, 5, 10, 0, 0, tzinfo=UTC).timestamp()

    def det_at(t: float, bbox: list[float], base: float = noon_base) -> dict[str, Any]:
        d = _det(camera_id=cam, track_id=1, t_sec=t, bbox=bbox)
        d["timestamp"] = base + t
        return d

    # Outside: evening UTC 20:00 → Jerusalem ~23:00
    evening = datetime(2026, 10, 5, 20, 0, 0, tzinfo=UTC).timestamp()
    dets = [
        det_at(0.0, BBOX_OUT, base=evening),
        det_at(1.0, BBOX_IN, base=evening),
    ]
    ids = await _pipe(gt_factory).handle_batch(
        dets, once_per_track=True, metrics_scope="video_lab", analysis_run_id="s11", finalize=True
    )
    assert ids == []


@pytest.mark.asyncio
async def test_s12_disabled_rule(gt_factory) -> None:
    cam = "cam_gt_s12"
    await _seed_zone_cam(
        gt_factory,
        cam_id=cam,
        rules=[
            {
                "enabled": False,
                "conditions": {
                    "trigger": "zone_enter",
                    "object_classes": ["person"],
                    "camera_id": cam,
                    "zone_id": "z_gt",
                },
            }
        ],
    )
    dets = [
        _det(camera_id=cam, track_id=1, t_sec=0.0, bbox=BBOX_OUT),
        _det(camera_id=cam, track_id=1, t_sec=1.0, bbox=BBOX_IN),
    ]
    ids = await _pipe(gt_factory).handle_batch(
        dets, once_per_track=True, metrics_scope="video_lab", analysis_run_id="s12", finalize=True
    )
    assert ids == []


@pytest.mark.asyncio
async def test_s13_cooldown_suppresses_presence_spam(gt_factory) -> None:
    cam = "cam_gt_s13"
    await _seed_zone_cam(
        gt_factory,
        cam_id=cam,
        rules=[
            {
                "cooldown_seconds": 30,
                "conditions": {
                    "trigger": "zone_presence",
                    "object_classes": ["person"],
                    "camera_id": cam,
                    "zone_id": "z_gt",
                    "min_duration_seconds": 0,
                },
            }
        ],
    )
    dets = [_det(camera_id=cam, track_id=1, t_sec=float(t), bbox=BBOX_IN) for t in range(0, 20)]
    ids = await _pipe(gt_factory).handle_batch(
        dets, once_per_track=True, metrics_scope="video_lab", analysis_run_id="s13", finalize=True
    )
    # once_per_track + cooldown → at most 1
    assert len(ids) <= 1


@pytest.mark.asyncio
async def test_s14_temporary_missed_detections_keep_presence(gt_factory) -> None:
    """Gap < stale threshold keeps presence; dwell continues on video time."""
    cam = "cam_gt_s14"
    await _seed_zone_cam(
        gt_factory,
        cam_id=cam,
        rules=[
            {
                "conditions": {
                    "trigger": "dwell",
                    "object_classes": ["person"],
                    "camera_id": cam,
                    "zone_id": "z_gt",
                    "min_duration_seconds": 5,
                }
            }
        ],
    )
    # Present at 0,1 then gap to 4,5 (gap 3s < default stale 5s)
    times = [0.0, 1.0, 4.0, 5.0, 6.0]
    dets = [_det(camera_id=cam, track_id=1, t_sec=t, bbox=BBOX_IN) for t in times]
    ids = await _pipe(gt_factory).handle_batch(
        dets, once_per_track=True, metrics_scope="video_lab", analysis_run_id="s14", finalize=True
    )
    async with gt_factory() as session:
        rows = (await session.execute(select(Event).where(Event.id.in_(ids)))).scalars().all()
    assert any(r.type == "dwell" for r in rows)


@pytest.mark.asyncio
async def test_s15_nearby_track_id_change_keeps_one_session(gt_factory) -> None:
    """Same nearby stay after an ID swap is one session, not a second entry."""
    cam = "cam_gt_s15"
    await _seed_zone_cam(
        gt_factory,
        cam_id=cam,
        rules=[
            {
                "conditions": {
                    "trigger": "zone_enter",
                    "object_classes": ["person"],
                    "camera_id": cam,
                    "zone_id": "z_gt",
                }
            }
        ],
    )
    dets = [
        _det(camera_id=cam, track_id=1, t_sec=0.0, bbox=BBOX_OUT),
        _det(camera_id=cam, track_id=1, t_sec=1.0, bbox=BBOX_IN),
        _det(camera_id=cam, track_id=99, t_sec=2.0, bbox=BBOX_OUT),
        _det(camera_id=cam, track_id=99, t_sec=3.0, bbox=BBOX_IN),
    ]
    ids = await _pipe(gt_factory).handle_batch(
        dets, once_per_track=True, metrics_scope="video_lab", analysis_run_id="s15", finalize=True
    )
    assert len(ids) == 1


@pytest.mark.asyncio
async def test_s17_independent_repeated_analysis_resets_state(gt_factory) -> None:
    cam = "cam_gt_s17"
    await _seed_zone_cam(
        gt_factory,
        cam_id=cam,
        rules=[
            {
                "conditions": {
                    "trigger": "zone_enter",
                    "object_classes": ["person"],
                    "camera_id": cam,
                    "zone_id": "z_gt",
                }
            }
        ],
    )
    dets = [
        _det(camera_id=cam, track_id=1, t_sec=0.0, bbox=BBOX_OUT),
        _det(camera_id=cam, track_id=1, t_sec=1.0, bbox=BBOX_IN),
    ]
    p1 = _pipe(gt_factory)
    ids1 = await p1.handle_batch(
        dets, once_per_track=True, metrics_scope="video_lab", analysis_run_id="s17a", finalize=True
    )
    p2 = _pipe(gt_factory)
    ids2 = await p2.handle_batch(
        dets, once_per_track=True, metrics_scope="video_lab", analysis_run_id="s17b", finalize=True
    )
    assert len(ids1) == 1
    assert len(ids2) == 1
    assert ids1 != ids2


@pytest.mark.asyncio
async def test_s18_multiple_active_rules(gt_factory) -> None:
    cam = "cam_gt_s18"
    await _seed_zone_cam(
        gt_factory,
        cam_id=cam,
        rules=[
            {
                "id": "r_enter18",
                "conditions": {
                    "trigger": "zone_enter",
                    "object_classes": ["person"],
                    "camera_id": cam,
                    "zone_id": "z_gt",
                },
            },
            {
                "id": "r_exit18",
                "conditions": {
                    "trigger": "zone_exit",
                    "object_classes": ["person"],
                    "camera_id": cam,
                    "zone_id": "z_gt",
                },
            },
        ],
    )
    dets = [
        _det(camera_id=cam, track_id=1, t_sec=0.0, bbox=BBOX_OUT),
        _det(camera_id=cam, track_id=1, t_sec=1.0, bbox=BBOX_IN),
        _det(camera_id=cam, track_id=1, t_sec=2.0, bbox=BBOX_OUT),
        _det(camera_id=cam, track_id=1, t_sec=2.6, bbox=BBOX_OUT),
    ]
    ids = await _pipe(gt_factory).handle_batch(
        dets, once_per_track=True, metrics_scope="video_lab", analysis_run_id="s18", finalize=True
    )
    async with gt_factory() as session:
        rows = (await session.execute(select(Event).where(Event.id.in_(ids)))).scalars().all()
    types = {r.type for r in rows}
    assert types == {"zone_enter", "zone_exit"}


@pytest.mark.asyncio
async def test_chunked_evaluation_matches_single_batch(gt_factory) -> None:
    """Progressive chunks must not change event counts vs one-shot finalize."""
    cam = "cam_gt_chunk"
    await _seed_zone_cam(
        gt_factory,
        cam_id=cam,
        rules=[
            {
                "conditions": {
                    "trigger": "zone_enter",
                    "object_classes": ["person"],
                    "camera_id": cam,
                    "zone_id": "z_gt",
                }
            }
        ],
    )
    dets = []
    for t in range(0, 40):
        bbox = BBOX_IN if t >= 5 else BBOX_OUT
        dets.append(_det(camera_id=cam, track_id=1, t_sec=float(t), bbox=bbox))

    single = await _pipe(gt_factory).handle_batch(
        dets, once_per_track=True, metrics_scope="video_lab", analysis_run_id="chunk_s", finalize=True
    )
    pipe = _pipe(gt_factory)
    chunk_ids: list[str] = []
    for i in range(0, len(dets), 10):
        part = dets[i : i + 10]
        last = i + 10 >= len(dets)
        chunk_ids.extend(
            await pipe.handle_batch(
                part,
                once_per_track=True,
                metrics_scope="video_lab",
                analysis_run_id="chunk_c",
                finalize=last,
                allow_stale_expiry=last,
            )
        )
    assert len(chunk_ids) == len(single) == 1
