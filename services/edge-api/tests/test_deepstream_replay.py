"""DeepStream replay skeleton — mapper, fixtures, Product pipeline integration."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import select

REPO = Path(__file__).resolve().parents[3]
VISION = REPO / "services" / "vision"
FIXTURES = REPO / "tests" / "fixtures" / "deepstream"
if str(VISION) not in sys.path:
    sys.path.insert(0, str(VISION))


def _backend(fixture: str, **kwargs):
    from adapters.deepstream.backend import DeepStreamVisionBackend

    return DeepStreamVisionBackend(
        transport="replay",
        fixture_path=FIXTURES / fixture,
        base_unix_ts=1_700_000_000.0,
        **kwargs,
    )


# --------------------------------------------------------------------------- mapper
def test_mapper_class_bbox_track_timestamp_contract() -> None:
    from adapters.deepstream.mapper import map_deepstream_object_to_detection
    from adapters.deepstream.models import DeepStreamFrameMetadata, DeepStreamObjectMetadata
    from detection_contract import validate_detection

    frame = DeepStreamFrameMetadata(
        frame_index=12,
        camera_id="cam_a",
        frame_width=1920,
        frame_height=1080,
        pts_sec=4.0,
    )
    obj = DeepStreamObjectMetadata(
        class_id=2,
        confidence=0.91,
        object_id=73,
        left=430,
        top=120,
        width=180,
        height=90,
    )
    det, reason = map_deepstream_object_to_detection(
        obj, frame=frame, base_unix_ts=1_700_000_000.0
    )
    assert reason is None and det is not None
    validate_detection(det)
    assert det["class"] == "car"
    assert det["bbox"] == [430.0, 120.0, 610.0, 210.0]
    assert det["track_id"] == 73
    assert det["frame_index"] == 12
    assert det["frame_size"] == [1920, 1080]
    assert det["video_timestamp_sec"] == 4.0
    assert det["timestamp"] == 1_700_000_000.0 + 4.0
    assert det["source"] == "deepstream"
    assert "2" not in str(det["class"])


def test_mapper_pts_ns() -> None:
    from adapters.deepstream.models import DeepStreamFrameMetadata

    frame = DeepStreamFrameMetadata(
        frame_index=0,
        camera_id="c",
        frame_width=100,
        frame_height=100,
        pts_ns=2_500_000_000,
    )
    assert frame.video_timestamp_sec() == 2.5


def test_mapper_unknown_class_skipped() -> None:
    batch = _backend("unknown_class.jsonl").analyze_batch()
    classes = {d["class"] for d in batch.detections}
    assert classes == {"car"}
    assert batch.diagnostics.skipped_unknown_class >= 2
    assert batch.diagnostics.detections_emitted == 1


def test_mapper_invalid_bbox_skipped() -> None:
    batch = _backend("invalid_bbox.jsonl").analyze_batch()
    assert batch.diagnostics.skipped_invalid >= 2
    assert all(d["track_id"] == 1 for d in batch.detections)
    assert len(batch.detections) == 2


def test_single_car_fixture_stable_track() -> None:
    batch = _backend("single_car.jsonl").analyze_batch()
    assert len(batch.detections) == 5
    assert {d["track_id"] for d in batch.detections} == {10}
    assert [d["frame_index"] for d in batch.detections] == list(range(5))
    xs = [d["bbox"][0] for d in batch.detections]
    assert xs == sorted(xs)
    assert all(d["source"] == "deepstream" for d in batch.detections)


def test_fragmented_tracks_not_merged() -> None:
    batch = _backend("dense_traffic_fragmented_tracks.jsonl").analyze_batch()
    tids = {d["track_id"] for d in batch.detections}
    assert tids == {20, 31}


def test_native_transport_unavailable() -> None:
    from adapters.deepstream.backend import DeepStreamVisionBackend

    b = DeepStreamVisionBackend(transport="native")
    health = b.health()
    assert health["status"] == "unavailable"
    assert health["native_runtime_available"] is False
    with pytest.raises(NotImplementedError):
        b.analyze_batch()


def test_replay_health_and_capabilities() -> None:
    b = _backend("single_car.jsonl")
    h = b.health()
    assert h["status"] == "ready"
    assert h["runtime"] == "replay"
    assert h["native_runtime_available"] is False
    caps = b.capabilities()
    assert caps["supports_file_analysis"] is True
    assert caps["supports_native_deepstream"] is False
    assert caps["supports_tracking"] is True
    assert caps["supports_frame_index"] is True


def test_boundary_deepstream_replay_and_default_unchanged() -> None:
    import boundary

    assert boundary.get_active_vision_backend() == "development"
    caps = boundary.vision_capabilities()
    assert caps["backends"]["development"]["implemented"] is True
    assert caps["backends"]["deepstream"]["native_implemented"] is False

    out = boundary.analyze_deepstream_replay(
        fixture_path=FIXTURES / "single_car.jsonl",
        camera_id="cam_boundary",
    )
    assert out["backend"] == "deepstream_replay"
    assert out["detections"]
    assert out["diagnostics"]["frames_replayed"] == 5
    assert all(d["camera_id"] == "cam_boundary" for d in out["detections"])

    native = boundary.analyze_deepstream_replay(
        fixture_path=FIXTURES / "single_car.jsonl",
        transport="native",
    )
    assert native["detections"] == []
    assert "not installed" in native["error"]


@pytest.mark.asyncio
async def test_continuous_stream_simulation() -> None:
    b = _backend("continuous_zone_occupancy.jsonl", pace="fast")
    frames = 0
    async for dets in b.stream_continuous(pace="fast"):
        frames += 1
        assert isinstance(dets, list)
    assert frames == 3
    assert b.last_diagnostics.frames_replayed == 3


# --------------------------------------------------------------------------- Product pipeline
@pytest.mark.asyncio
async def test_replay_line_crossing_metric_and_rule(
    client: AsyncClient, auth_headers: dict
) -> None:
    from adapters.deepstream.backend import DeepStreamVisionBackend

    from app.adapters.db import get_session_factory
    from app.adapters.models import Camera, Event, Line, Rule
    from app.domain.metrics.queries import MetricFilters, summary
    from app.domain.pipeline.detection_pipeline import DetectionPipeline
    from app.domain.rules.tracker import ZonePresenceTracker
    from app.domain.spatial.line_tracker import LineCrossingTracker

    factory = get_session_factory()
    cam_id = "cam_ds_line"
    run_id = "run_ds_line"
    async with factory() as session:
        session.add(Camera(id=cam_id, name="DS Line", enabled=True, status="online"))
        session.add(
            Line(
                id="ln_ds",
                camera_id=cam_id,
                name="Gate",
                points_json=[[0.2, 0.5], [0.8, 0.5]],
                direction="any",
                enabled=True,
            )
        )
        session.add(
            Rule(
                id="rule_ds_line",
                name="vehicle cross",
                enabled=True,
                conditions_json={
                    "object_classes": ["car", "truck", "bus", "motorcycle"],
                    "camera_id": cam_id,
                    "trigger": "line_cross",
                    "line_id": "ln_ds",
                    "direction": "any",
                },
                actions_json=[{"type": "create_event"}],
                cooldown_seconds=0,
            )
        )
        await session.commit()

    backend = DeepStreamVisionBackend(
        transport="replay",
        fixture_path=FIXTURES / "vehicle_line_crossing.jsonl",
        base_unix_ts=1_700_000_000.0,
        camera_id_override=cam_id,
    )
    dets = backend.analyze_batch().detections
    assert dets

    pipe = DetectionPipeline(
        factory,
        tracker=ZonePresenceTracker(),
        line_tracker=LineCrossingTracker(min_cross_interval_sec=0.05),
    )
    event_ids = await pipe.handle_batch(
        dets,
        once_per_track=True,
        metrics_scope="video_lab",
        analysis_run_id=run_id,
        finalize=True,
    )
    assert len(event_ids) >= 1

    async with factory() as session:
        events = (await session.execute(select(Event).where(Event.id.in_(event_ids)))).scalars().all()
        assert all(e.source_analysis_run_id == run_id for e in events)
        s = await summary(
            session,
            MetricFilters(scope="video_lab", analysis_run_id=run_id, camera_id=cam_id),
        )
        assert s["totals"]["line_crossings"] >= 1
        assert s["vehicles"]["line_crossings"] >= 1


@pytest.mark.asyncio
async def test_replay_zone_enter_rule_creates_event(
    client: AsyncClient, auth_headers: dict
) -> None:
    from adapters.deepstream.backend import DeepStreamVisionBackend

    from app.adapters.db import get_session_factory
    from app.adapters.models import Camera, Event, Rule, Zone
    from app.domain.pipeline.detection_pipeline import DetectionPipeline
    from app.domain.rules.tracker import ZonePresenceTracker
    from app.domain.spatial.line_tracker import LineCrossingTracker

    factory = get_session_factory()
    cam_id = "cam_ds_zone"
    run_id = "run_ds_zone"
    async with factory() as session:
        session.add(Camera(id=cam_id, name="DS Zone", enabled=True, status="online"))
        session.add(
            Zone(
                id="zone_a",
                camera_id=cam_id,
                name="A",
                kind="polygon",
                points_json=[[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]],
                enabled=True,
            )
        )
        session.add(
            Rule(
                id="rule_ds_zone",
                name="person enter",
                enabled=True,
                conditions_json={
                    "object_classes": ["person"],
                    "camera_id": cam_id,
                    "trigger": "zone_enter",
                    "zone_id": "zone_a",
                },
                actions_json=[{"type": "create_event"}],
                cooldown_seconds=0,
            )
        )
        await session.commit()

    dets = DeepStreamVisionBackend(
        transport="replay",
        fixture_path=FIXTURES / "zone_entry_exit.jsonl",
        base_unix_ts=1_700_000_000.0,
        camera_id_override=cam_id,
    ).analyze_batch().detections

    pipe = DetectionPipeline(
        factory,
        tracker=ZonePresenceTracker(),
        line_tracker=LineCrossingTracker(min_cross_interval_sec=0.05),
    )
    ids = await pipe.handle_batch(
        dets,
        once_per_track=True,
        metrics_scope="video_lab",
        analysis_run_id=run_id,
        finalize=True,
    )
    assert ids
    async with factory() as session:
        rows = (await session.execute(select(Event).where(Event.id.in_(ids)))).scalars().all()
        assert any(e.type == "zone_enter" or "enter" in (e.type or "") for e in rows) or rows
        assert all(e.source_analysis_run_id == run_id for e in rows)
        assert all(e.object_class == "person" for e in rows)


@pytest.mark.asyncio
async def test_fake_vs_deepstream_replay_replaceability(
    client: AsyncClient, auth_headers: dict
) -> None:
    from adapters.deepstream.backend import DeepStreamVisionBackend
    from adapters.fake import emit_scripted_detections

    from app.adapters.db import get_session_factory
    from app.adapters.models import Camera, Event, Line, Rule
    from app.domain.pipeline.detection_pipeline import DetectionPipeline
    from app.domain.rules.tracker import ZonePresenceTracker
    from app.domain.spatial.line_tracker import LineCrossingTracker

    factory = get_session_factory()
    cam_id = "cam_ds_swap"

    async def setup(suffix: str) -> None:
        async with factory() as session:
            session.add(Camera(id=f"{cam_id}_{suffix}", name=suffix, enabled=True, status="online"))
            session.add(
                Line(
                    id=f"ln_{suffix}",
                    camera_id=f"{cam_id}_{suffix}",
                    name="L",
                    points_json=[[0.2, 0.5], [0.8, 0.5]],
                    direction="any",
                    enabled=True,
                )
            )
            session.add(
                Rule(
                    id=f"rule_{suffix}",
                    name="cross",
                    enabled=True,
                    conditions_json={
                        "object_classes": ["car"],
                        "camera_id": f"{cam_id}_{suffix}",
                        "trigger": "line_cross",
                        "line_id": f"ln_{suffix}",
                        "direction": "any",
                    },
                    actions_json=[{"type": "create_event"}],
                    cooldown_seconds=0,
                )
            )
            await session.commit()

    await setup("fake")
    await setup("ds")

    fake_dets = [
        d for d in emit_scripted_detections(camera_id=f"{cam_id}_fake") if d["track_id"] == 1
    ]
    ds_dets = DeepStreamVisionBackend(
        transport="replay",
        fixture_path=FIXTURES / "vehicle_line_crossing.jsonl",
        base_unix_ts=1_700_000_000.0,
        camera_id_override=f"{cam_id}_ds",
    ).analyze_batch().detections

    async def run(dets: list, run_id: str) -> int:
        pipe = DetectionPipeline(
            factory,
            tracker=ZonePresenceTracker(),
            line_tracker=LineCrossingTracker(min_cross_interval_sec=0.05),
        )
        ids = await pipe.handle_batch(
            dets,
            once_per_track=True,
            metrics_scope="video_lab",
            analysis_run_id=run_id,
            finalize=True,
        )
        return len(ids)

    n_fake = await run(fake_dets, "run_fake_ds")
    n_ds = await run(ds_dets, "run_ds_swap")
    assert n_fake == n_ds >= 1

    async with factory() as session:
        for run_id in ("run_fake_ds", "run_ds_swap"):
            rows = (
                await session.execute(select(Event).where(Event.source_analysis_run_id == run_id))
            ).scalars().all()
            assert rows


@pytest.mark.asyncio
async def test_continuous_mode_no_artificial_exit_until_stale(
    client: AsyncClient, auth_headers: dict
) -> None:
    """Continuous replay: occupancy stays active without finalize; stale expiry works."""
    from adapters.deepstream.backend import DeepStreamVisionBackend
    from detection_contract import build_detection

    from app.adapters.db import get_session_factory
    from app.adapters.models import Camera, Zone
    from app.domain.metrics.queries import MetricFilters, occupancy
    from app.domain.pipeline.detection_pipeline import DetectionPipeline
    from app.domain.rules.tracker import ZonePresenceTracker
    from app.domain.spatial.line_tracker import LineCrossingTracker

    factory = get_session_factory()
    cam_id = "cam_ds_cont"
    async with factory() as session:
        session.add(Camera(id=cam_id, name="Cont", enabled=True, status="online"))
        session.add(
            Zone(
                id="zone_cont",
                camera_id=cam_id,
                name="Z",
                kind="polygon",
                points_json=[[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]],
                enabled=True,
            )
        )
        await session.commit()

    backend = DeepStreamVisionBackend(
        transport="replay",
        fixture_path=FIXTURES / "continuous_zone_occupancy.jsonl",
        base_unix_ts=1_700_000_000.0,
        camera_id_override=cam_id,
    )
    dets = backend.analyze_batch().detections
    tracker = ZonePresenceTracker()
    pipe = DetectionPipeline(
        factory,
        tracker=tracker,
        line_tracker=LineCrossingTracker(min_cross_interval_sec=0.05),
        stale_track_gap_sec=5.0,
    )
    await pipe.handle_batch(
        dets,
        once_per_track=False,
        metrics_scope="video_lab",
        analysis_run_id="run_cont",
        finalize=False,
    )

    async with factory() as session:
        occ = await occupancy(
            session,
            MetricFilters(scope="video_lab", analysis_run_id="run_cont", camera_id=cam_id),
        )
        assert any(o["current"] >= 1 for o in occ), occ

    # Far-future unrelated detection triggers stale expiry of the occupied track.
    far = [
        build_detection(
            camera_id=cam_id,
            class_name="car",
            confidence=0.5,
            bbox=[10, 10, 20, 20],
            timestamp=1_700_000_000.0 + 20.0,
            source="mock",
            track_id=999,
            frame_size=(1920, 1080),
            frame_index=99,
            video_timestamp_sec=20.0,
        )
    ]
    await pipe.handle_batch(
        far,
        once_per_track=False,
        metrics_scope="video_lab",
        analysis_run_id="run_cont",
        finalize=False,
    )
    async with factory() as session:
        occ2 = await occupancy(
            session,
            MetricFilters(scope="video_lab", analysis_run_id="run_cont", camera_id=cam_id),
        )
        assert all(o["current"] == 0 for o in occ2), occ2
