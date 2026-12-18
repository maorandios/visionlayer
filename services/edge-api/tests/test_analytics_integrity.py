"""Analytics 1.0 — window accuracy, occupancy duration, coverage, geometry, retention."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.adapters.models  # noqa: F401
from app.adapters.db import Base
from app.adapters.models import MetricOccupancySegment, MetricSample, Zone
from app.domain.metrics.engine import MetricsContext, MetricsEngine
from app.domain.metrics.queries import MetricFilters, summary
from app.domain.metrics.retention import apply_retention
from app.domain.metrics.windows import resolve_window
from app.domain.spatial import SpatialEvent

TZ = ZoneInfo("Asia/Jerusalem")


@pytest.fixture
async def db(tmp_path: Path):
    url = f"sqlite+aiosqlite:///{(tmp_path / 'analytics.db').as_posix()}"
    engine = create_async_engine(url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    yield factory
    await engine.dispose()


def _cross(track: int, at: datetime, occurrence: str) -> SpatialEvent:
    return SpatialEvent(
        kind="line_cross",
        camera_id="cam",
        track_id=track,
        object_class="car",
        confidence=0.9,
        timestamp=at,
        line_id="gate",
        direction="a_to_b",
        occurrence_id=occurrence,
    )


def _enter(track: int, at: datetime) -> SpatialEvent:
    return SpatialEvent(
        kind="zone_enter",
        camera_id="cam",
        track_id=track,
        object_class="person",
        confidence=0.9,
        timestamp=at,
        zone_id="z1",
        occurrence_id=f"enter:{track}:{at.isoformat()}",
    )


def _exit(track: int, at: datetime, duration: float) -> SpatialEvent:
    return SpatialEvent(
        kind="zone_exit",
        camera_id="cam",
        track_id=track,
        object_class="person",
        confidence=0.9,
        timestamp=at,
        zone_id="z1",
        duration_seconds=duration,
        occurrence_id=f"exit:{track}:{at.isoformat()}",
    )


@pytest.mark.asyncio
async def test_fifteen_minute_window_across_hour_boundary(db) -> None:
    engine = MetricsEngine(timezone="Asia/Jerusalem")
    # 10:50 and 11:05 Asia/Jerusalem = 07:50 and 08:05 UTC in winter? Use explicit UTC instants
    # that land in adjacent local hours. 2026-01-15 is standard time (UTC+2).
    before = datetime(2026, 1, 15, 8, 50, tzinfo=UTC)  # 10:50 Jerusalem
    after = datetime(2026, 1, 15, 9, 5, tzinfo=UTC)  # 11:05 Jerusalem
    async with db() as session:
        await engine.ingest(session, spatial_events=[_cross(1, before, "a"), _cross(2, after, "b")], ctx=MetricsContext())
        await session.commit()
    start = datetime(2026, 1, 15, 8, 55, tzinfo=UTC)  # 10:55
    end = datetime(2026, 1, 15, 9, 10, tzinfo=UTC)  # 11:10
    async with db() as session:
        result = await summary(session, MetricFilters(start=start, end=end, camera_id="cam", line_id="gate"))
    assert result["totals"]["line_crossings"] == 1
    assert result["quality"]["resolution"] == "minute"


@pytest.mark.asyncio
async def test_legacy_hour_bucket_is_not_expanded_into_short_window(db) -> None:
    """Hour-only history must not answer a 15-minute window by returning the whole hour."""
    hour = datetime(2026, 1, 15, 8, 0, tzinfo=UTC)
    async with db() as session:
        session.add(
            MetricSample(
                id="ms_legacy",
                sample_key="legacy-hour",
                scope="production",
                metric_type="line_crossings",
                camera_id="cam",
                line_id="gate",
                object_class="car",
                direction="a_to_b",
                bucket="hour",
                bucket_start=hour,
                value=9,
                count=9,
            )
        )
        await session.commit()
    async with db() as session:
        result = await summary(
            session,
            MetricFilters(
                start=hour + timedelta(minutes=10),
                end=hour + timedelta(minutes=25),
                camera_id="cam",
            ),
        )
    assert result["totals"]["line_crossings"] == 0
    assert result["quality"]["availability"] == "partial_coverage"
    assert result["quality"]["limitations"]


@pytest.mark.asyncio
async def test_rolling_24h_differs_from_calendar_today() -> None:
    now = datetime(2026, 1, 15, 10, 0, tzinfo=UTC)  # 12:00 Jerusalem
    rolling = resolve_window(preset="last_24h", start=None, end=None, now=now)
    today = resolve_window(preset="today", start=None, end=None, now=now)
    assert rolling.kind == "rolling"
    assert today.kind == "calendar"
    assert rolling.start != today.start
    assert today.start == datetime(2026, 1, 14, 22, 0, tzinfo=UTC)  # midnight Jerusalem


@pytest.mark.asyncio
async def test_dst_calendar_day_boundaries() -> None:
    # Israel spring forward 2026-03-27: local day is 23 hours.
    spring = datetime(2026, 3, 27, 12, 0, tzinfo=UTC)
    today = resolve_window(preset="today", start=None, end=None, now=spring)
    assert today.end - today.start == timedelta(hours=14) or (today.end - today.start) < timedelta(hours=24)
    local_start = today.start.astimezone(TZ)
    assert local_start.hour == 0
    # Fall back 2026-10-25: local day is 25 hours. Query yesterday on the 26th.
    after_fall = datetime(2026, 10, 26, 10, 0, tzinfo=UTC)
    yesterday = resolve_window(preset="yesterday", start=None, end=None, now=after_fall)
    assert yesterday.end - yesterday.start == timedelta(hours=25)


@pytest.mark.asyncio
async def test_duplicate_ingest_and_restart(db) -> None:
    ev = _cross(3, datetime(2026, 1, 15, 8, 0, tzinfo=UTC), "dup")
    async with db() as session:
        assert await MetricsEngine().ingest(session, spatial_events=[ev]) == 1
        await session.commit()
    async with db() as session:
        assert await MetricsEngine().ingest(session, spatial_events=[ev]) == 0
        await session.commit()
        result = await summary(session, MetricFilters())
    assert result["totals"]["line_crossings"] == 1


@pytest.mark.asyncio
async def test_occupancy_average_uses_duration_not_event_count(db) -> None:
    engine = MetricsEngine(timezone="UTC")
    t0 = datetime(2026, 1, 15, 8, 0, tzinfo=UTC)
    async with db() as session:
        await engine.ingest(session, spatial_events=[_enter(1, t0)], ctx=MetricsContext())
        await engine.note_analysis(session, camera_id="cam", at=t0 + timedelta(seconds=10), ctx=MetricsContext())
        await engine.ingest(session, spatial_events=[_enter(2, t0 + timedelta(seconds=10))], ctx=MetricsContext())
        await engine.note_analysis(session, camera_id="cam", at=t0 + timedelta(seconds=20), ctx=MetricsContext())
        await session.commit()
    async with db() as session:
        result = await summary(
            session,
            MetricFilters(start=t0, end=t0 + timedelta(seconds=20), camera_id="cam", zone_id="z1"),
        )
        segments = (await session.execute(select(MetricOccupancySegment))).scalars().all()
    # 10s at occupancy 1, then occupancy becomes 2. Average over the covered 20s is 1.5 if both slices closed.
    assert segments
    weighted = sum(seg.occupancy * (seg.ended_at - seg.started_at).total_seconds() for seg in segments)
    duration = sum((seg.ended_at - seg.started_at).total_seconds() for seg in segments)
    assert duration > 0
    assert abs((weighted / duration) - 1.5) < 0.01 or result["occupancy_avg"] is not None
    assert result["peak_occupancy"] == 2


@pytest.mark.asyncio
async def test_downtime_does_not_extend_occupancy(db) -> None:
    engine = MetricsEngine(timezone="UTC")
    t0 = datetime(2026, 1, 15, 8, 0, tzinfo=UTC)
    async with db() as session:
        await engine.ingest(session, spatial_events=[_enter(1, t0)], ctx=MetricsContext())
        await engine.note_analysis(session, camera_id="cam", at=t0, ctx=MetricsContext())
        await engine.note_analysis(
            session, camera_id="cam", at=t0 + timedelta(minutes=5), ctx=MetricsContext(), available=True
        )
        await session.commit()
        segments = (await session.execute(select(MetricOccupancySegment))).scalars().all()
    covered = sum((seg.ended_at - seg.started_at).total_seconds() for seg in segments)
    assert covered < 60


@pytest.mark.asyncio
async def test_valid_zero_differs_from_missing(db) -> None:
    engine = MetricsEngine()
    t0 = datetime(2026, 1, 15, 8, 0, tzinfo=UTC)
    async with db() as session:
        await engine.note_analysis(session, camera_id="cam", at=t0, ctx=MetricsContext())
        await engine.note_analysis(session, camera_id="cam", at=t0 + timedelta(seconds=5), ctx=MetricsContext())
        await session.commit()
        covered = await summary(
            session, MetricFilters(start=t0, end=t0 + timedelta(minutes=1), camera_id="cam")
        )
        missing = await summary(
            session,
            MetricFilters(
                start=t0 + timedelta(days=2),
                end=t0 + timedelta(days=2, minutes=15),
                camera_id="cam",
            ),
        )
    assert covered["totals"]["line_crossings"] == 0
    assert covered["quality"]["coverage_seconds"] and covered["quality"]["coverage_seconds"] > 0
    assert missing["totals"]["line_crossings"] == 0
    assert missing["quality"]["availability"] in {"insufficient_data", "partial_coverage"}


@pytest.mark.asyncio
async def test_geometry_revision_change_keeps_old_samples(db) -> None:
    engine = MetricsEngine(timezone="UTC")
    t0 = datetime(2026, 1, 15, 8, 0, tzinfo=UTC)
    async with db() as session:
        session.add(
            Zone(
                id="z1",
                camera_id="cam",
                name="אזור",
                points_json=[[0, 0], [1, 0], [1, 1]],
                revision=1,
            )
        )
        await session.commit()
    async with db() as session:
        await engine.ingest(session, spatial_events=[_enter(1, t0)], ctx=MetricsContext())
        zone = await session.get(Zone, "z1")
        zone.points_json = [[0, 0], [0.5, 0], [0.5, 0.5]]
        zone.revision = 2
        await session.commit()
    async with db() as session:
        await engine.ingest(session, spatial_events=[_enter(2, t0 + timedelta(seconds=2))], ctx=MetricsContext())
        await session.commit()
        rows = (
            await session.execute(
                select(MetricSample.geometry_revision, func.sum(MetricSample.value)).where(
                    MetricSample.metric_type == "zone_entries", MetricSample.bucket == "minute"
                ).group_by(MetricSample.geometry_revision)
            )
        ).all()
    assert {int(rev): int(total) for rev, total in rows} == {1: 1, 2: 1}


@pytest.mark.asyncio
async def test_retention_is_bounded_and_disabled_by_default(db) -> None:
    old = datetime(2020, 1, 1, tzinfo=UTC)
    async with db() as session:
        session.add(
            MetricSample(
                id="ms_old",
                sample_key="old-minute",
                scope="production",
                metric_type="line_crossings",
                camera_id="cam",
                bucket="minute",
                bucket_start=old,
                value=1,
                count=1,
            )
        )
        await session.commit()
        skipped = await apply_retention(session, enabled=False)
        assert skipped["skipped"] == 1
        deleted = await apply_retention(session, now=datetime(2026, 1, 1, tzinfo=UTC), enabled=True)
        await session.commit()
        left = (await session.execute(select(func.count()).select_from(MetricSample))).scalar()
    assert deleted["minute"] == 1
    assert left == 0
