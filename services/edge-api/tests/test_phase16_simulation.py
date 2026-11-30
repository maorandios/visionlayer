"""Phase 1.6 — incremental rules, EOS semantics, session isolation."""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from detection_contract import build_detection

from app.adapters.db import get_session_factory
from app.adapters.models import Camera, Event, Rule, Zone
from app.domain.pipeline.detection_pipeline import DetectionPipeline
from app.domain.rules.tracker import ZonePresenceTracker
from app.domain.spatial.line_tracker import LineCrossingTracker

BASE = 1_700_100_000.0
FRAME = [1000, 1000]
ZONE_POLY = [[0.4, 0.4], [0.8, 0.4], [0.8, 0.8], [0.4, 0.8]]
BBOX_IN = [400, 400, 600, 600]
BBOX_OUT = [50, 50, 150, 100]


def _det(cam: str, tid: int, t: float, bbox: list[float]) -> dict:
    return build_detection(
        camera_id=cam,
        class_name="person",
        confidence=0.9,
        bbox=bbox,
        frame_size=FRAME,
        track_id=tid,
        timestamp=BASE + t,
        video_timestamp_sec=t,
        source="development_video",
    )


@pytest.fixture
async def factory(client: AsyncClient):
    _ = client
    return get_session_factory()


def _pipe(factory) -> DetectionPipeline:
    return DetectionPipeline(
        factory,
        tracker=ZonePresenceTracker(),
        line_tracker=LineCrossingTracker(min_cross_interval_sec=0.05),
    )


async def _seed(factory, cam: str) -> None:
    async with factory() as session:
        session.add(Camera(id=cam, name=cam, enabled=True, status="online"))
        session.add(
            Zone(
                id=f"z_{cam}",
                camera_id=cam,
                name="Z",
                kind="polygon",
                points_json=ZONE_POLY,
                enabled=True,
            )
        )
        session.add(
            Rule(
                id=f"r_{cam}",
                name="enter",
                enabled=True,
                conditions_json={
                    "trigger": "zone_enter",
                    "object_classes": ["person"],
                    "camera_id": cam,
                    "zone_id": f"z_{cam}",
                },
                actions_json=[{"type": "create_event"}],
                cooldown_seconds=0,
            )
        )
        await session.commit()


@pytest.mark.asyncio
async def test_incremental_chunks_emit_event_before_eof(factory) -> None:
    """Events from early frames must be creatable before later frames arrive."""
    cam = "cam_p16_inc"
    await _seed(factory, cam)
    pipe = _pipe(factory)
    early = [
        _det(cam, 1, 0.0, BBOX_OUT),
        _det(cam, 1, 1.0, BBOX_IN),
    ]
    ids_early = await pipe.handle_batch(
        early,
        once_per_track=True,
        metrics_scope="video_lab",
        analysis_run_id="p16_inc",
        finalize=False,
        allow_stale_expiry=False,
        emit_exit_rules=False,
    )
    assert len(ids_early) == 1
    # Later frames continue without re-firing enter
    late = [_det(cam, 1, float(t), BBOX_IN) for t in range(2, 20)]
    ids_late = await pipe.handle_batch(
        late,
        once_per_track=True,
        metrics_scope="video_lab",
        analysis_run_id="p16_inc",
        finalize=True,
        allow_stale_expiry=True,
        emit_exit_rules=False,
    )
    assert ids_late == []


@pytest.mark.asyncio
async def test_source_timestamp_propagates_to_event(factory) -> None:
    cam = "cam_p16_ts"
    await _seed(factory, cam)
    ids = await _pipe(factory).handle_batch(
        [_det(cam, 1, 0.0, BBOX_OUT), _det(cam, 1, 3.5, BBOX_IN)],
        once_per_track=True,
        metrics_scope="video_lab",
        analysis_run_id="p16_ts",
        finalize=False,
        allow_stale_expiry=False,
    )
    async with factory() as session:
        row = (await session.execute(select(Event).where(Event.id == ids[0]))).scalar_one()
    assert row.payload_json.get("video_timestamp_sec") == pytest.approx(3.5)


@pytest.mark.asyncio
async def test_finalize_stream_metrics_without_exit_alert(factory) -> None:
    cam = "cam_p16_eos"
    await _seed(factory, cam)
    # Also add exit rule
    async with factory() as session:
        session.add(
            Rule(
                id=f"r_exit_{cam}",
                name="exit",
                enabled=True,
                conditions_json={
                    "trigger": "zone_exit",
                    "object_classes": ["person"],
                    "camera_id": cam,
                    "zone_id": f"z_{cam}",
                },
                actions_json=[{"type": "create_event"}],
                cooldown_seconds=0,
            )
        )
        await session.commit()

    pipe = _pipe(factory)
    await pipe.handle_batch(
        [_det(cam, 1, 0.0, BBOX_IN), _det(cam, 1, 1.0, BBOX_IN)],
        once_per_track=True,
        metrics_scope="video_lab",
        analysis_run_id="p16_eos",
        finalize=False,
        allow_stale_expiry=False,
    )
    ids = await pipe.finalize_stream(
        cam, metrics_scope="video_lab", analysis_run_id="p16_eos", emit_exit_rules=False
    )
    assert ids == []


@pytest.mark.asyncio
async def test_restart_clears_run_dedupe(factory) -> None:
    cam = "cam_p16_rst"
    await _seed(factory, cam)
    pipe = _pipe(factory)
    dets = [_det(cam, 1, 0.0, BBOX_OUT), _det(cam, 1, 1.0, BBOX_IN)]
    ids1 = await pipe.handle_batch(
        dets,
        once_per_track=True,
        metrics_scope="video_lab",
        analysis_run_id="run_a",
        finalize=True,
        emit_exit_rules=False,
    )
    pipe.clear_run_dedupe()
    pipe.tracker.clear_camera(cam)
    ids2 = await pipe.handle_batch(
        dets,
        once_per_track=True,
        metrics_scope="video_lab",
        analysis_run_id="run_b",
        finalize=True,
        emit_exit_rules=False,
    )
    assert len(ids1) == 1
    assert len(ids2) == 1
    assert ids1[0] != ids2[0]
