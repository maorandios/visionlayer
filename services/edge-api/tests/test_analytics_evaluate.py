"""Analytics 1.4 — definition evaluation stays honest about missing and live data."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.adapters.models  # noqa: F401
from app.adapters.db import Base
from app.adapters.models import Event, MetricCoverageInterval, MetricDwellSession, MetricOccupancySegment, MetricState
from app.domain.metrics.catalog import SELECTABLE_IDS, catalog_payload
from app.domain.metrics.definitions import validate_definition_payload
from app.domain.metrics.engine import MetricsContext, MetricsEngine
from app.domain.metrics.evaluate import evaluate_metric
from app.domain.spatial import SpatialEvent


@pytest.fixture
async def db(tmp_path: Path):
    url = f"sqlite+aiosqlite:///{(tmp_path / 'evaluate.db').as_posix()}"
    engine = create_async_engine(url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    yield factory
    await engine.dispose()


def test_catalog_marks_every_entry_selectable() -> None:
    payload = catalog_payload()
    ids = {item["id"] for item in payload["metrics"]}
    assert "dwell_active_over" in ids
    assert ids == SELECTABLE_IDS
    assert all(item["selectable"] and item["availability"] == "implemented" for item in payload["metrics"])


def test_threshold_metric_rejected_without_threshold() -> None:
    errs = validate_definition_payload(
        metric_type="dwell_completed_over",
        object_type="person",
        scope_type="zone",
        zone_id="z1",
        line_id=None,
        direction=None,
        params={},
    )
    assert any("סף" in e for e in errs)


@pytest.mark.asyncio
async def test_stale_live_occupancy_is_not_zero(db) -> None:
    async with db() as session:
        reading = await evaluate_metric(
            session,
            metric_type="occupancy_current",
            camera_id="cam",
            zone_id="z1",
            object_type="person",
            frame_fresh=False,
        )
    assert reading["value"] is None
    assert reading["availability"] == "stale"


@pytest.mark.asyncio
async def test_camera_objects_use_fresh_tracks(db) -> None:
    async with db() as session:
        reading = await evaluate_metric(
            session,
            metric_type="camera_objects_current",
            camera_id="cam",
            object_type="person",
            frame_fresh=True,
            live_tracks=[
                {"track_id": 1, "class": "person"},
                {"track_id": 1, "class": "person"},
                {"track_id": 2, "class": "car"},
            ],
        )
    assert reading["value"] == 1
    assert reading["availability"] == "live"


@pytest.mark.asyncio
async def test_occupancy_above_and_dwell_threshold(db) -> None:
    now = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
    async with db() as session:
        session.add(
            MetricOccupancySegment(
                id="seg1",
                scope="production",
                camera_id="cam",
                zone_id="z1",
                started_at=now - timedelta(minutes=10),
                ended_at=now - timedelta(minutes=4),
                occupancy=3,
                counts_json={"person": 3},
            )
        )
        session.add(
            MetricDwellSession(
                id="dw1",
                source_key="dw1",
                scope="production",
                camera_id="cam",
                zone_id="z1",
                object_class="person",
                ended_at=now - timedelta(minutes=2),
                duration_seconds=45,
                completed=True,
            )
        )
        session.add(
            MetricCoverageInterval(
                id="cov1",
                scope="production",
                camera_id="cam",
                started_at=now - timedelta(minutes=15),
                ended_at=now,
                last_seen_at=now,
                reason="analysis",
            )
        )
        await session.commit()
        above = await evaluate_metric(
            session,
            metric_type="occupancy_above",
            camera_id="cam",
            zone_id="z1",
            object_type="person",
            threshold=2,
            window="last_15m",
            now=now,
        )
        over = await evaluate_metric(
            session,
            metric_type="dwell_completed_over",
            camera_id="cam",
            zone_id="z1",
            object_type="person",
            threshold=30,
            window="last_15m",
            now=now,
        )
        missing = await evaluate_metric(
            session,
            metric_type="occupancy_above",
            camera_id="cam",
            zone_id="other",
            object_type="person",
            threshold=2,
            window="last_15m",
            now=now,
        )
    assert above["value"] == 360
    assert over["value"] == 1
    assert missing["value"] is None


@pytest.mark.asyncio
async def test_active_dwell_and_alert_breakdown(db) -> None:
    now = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
    async with db() as session:
        session.add(
            MetricState(
                state_key="production|-|occupancy|cam|z1",
                scope="production",
                kind="occupancy",
                camera_id="cam",
                zone_id="z1",
                value_json={
                    "active": {"7": "person"},
                    "entered_at": {"7": (now - timedelta(seconds=40)).isoformat()},
                    "current": 1,
                    "valid": True,
                },
            )
        )
        session.add(
            Event(
                id="ev1",
                camera_id="cam",
                rule_id="rule-a",
                type="zone_enter",
                severity="critical",
                started_at=now - timedelta(minutes=3),
                payload_json={},
                context_json={"rule_name": "כניסה"},
            )
        )
        session.add(
            Event(
                id="ev-lab",
                camera_id="cam",
                rule_id="rule-a",
                type="zone_enter",
                severity="warning",
                started_at=now - timedelta(minutes=2),
                source_analysis_run_id="lab-1",
                payload_json={},
                context_json={},
            )
        )
        await session.commit()
        active = await evaluate_metric(
            session,
            metric_type="dwell_active",
            camera_id="cam",
            zone_id="z1",
            object_type="person",
            frame_fresh=True,
            now=now,
        )
        over = await evaluate_metric(
            session,
            metric_type="dwell_active_over",
            camera_id="cam",
            zone_id="z1",
            object_type="person",
            threshold=30,
            frame_fresh=True,
            now=now,
        )
        severity = await evaluate_metric(
            session,
            metric_type="alerts_by_severity",
            camera_id="cam",
            window="last_15m",
            now=now,
        )
        by_rule = await evaluate_metric(
            session,
            metric_type="alerts_by_rule",
            camera_id="cam",
            window="last_15m",
            now=now,
        )
    assert active["value"] == 40
    assert over["value"] == 1
    assert severity["value"] == 1
    assert severity["breakdown"] == [{"key": "critical", "value": 1}]
    assert by_rule["breakdown"][0]["key"] == "כניסה"


@pytest.mark.asyncio
async def test_peak_and_comparison_need_history(db) -> None:
    engine = MetricsEngine(timezone="Asia/Jerusalem")
    now = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
    async with db() as session:
        for i, minute in enumerate((8, 3)):
            await engine.ingest(
                session,
                spatial_events=[
                    SpatialEvent(
                        kind="zone_enter",
                        camera_id="cam",
                        track_id=i + 1,
                        object_class="person",
                        confidence=0.9,
                        timestamp=now - timedelta(minutes=minute),
                        zone_id="z1",
                        occurrence_id=f"enter-{i}",
                    )
                ],
                ctx=MetricsContext(scope="production"),
            )
        await session.commit()
        peak = await evaluate_metric(
            session,
            metric_type="peak_activity_period",
            camera_id="cam",
            zone_id="z1",
            object_type="person",
            window="last_15m",
            now=now,
        )
        comparison = await evaluate_metric(
            session,
            metric_type="period_comparison",
            camera_id="cam",
            zone_id="z1",
            object_type="person",
            window="last_15m",
            now=now,
        )
    assert peak["value"] == 1
    assert peak["stats"]["peak_at"]
    assert comparison["value"] is None
    assert comparison["comparison"]["change_ratio"] is None
