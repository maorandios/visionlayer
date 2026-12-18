"""Ledger rows are the idempotency record. Deleting them lets a replay double-count."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.adapters.models  # noqa: F401
from app.adapters.db import Base
from app.adapters.models import MetricLedger, MetricSample
from app.domain.metrics.engine import MetricsContext, MetricsEngine
from app.domain.spatial import SpatialEvent


@pytest.fixture
async def db(tmp_path: Path):
    url = f"sqlite+aiosqlite:///{(tmp_path / 'ledger.db').as_posix()}"
    engine = create_async_engine(url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    yield factory
    await engine.dispose()


def _enter() -> SpatialEvent:
    return SpatialEvent(
        kind="zone_enter",
        camera_id="cam",
        track_id=1,
        object_class="person",
        confidence=0.9,
        timestamp=datetime(2026, 12, 18, 8, 0, tzinfo=UTC),
        zone_id="z1",
        occurrence_id="enter-1",
    )


@pytest.mark.asyncio
async def test_replay_is_ignored_while_ledger_row_exists(db) -> None:
    engine = MetricsEngine()
    async with db() as session:
        await engine.ingest(session, spatial_events=[_enter()], ctx=MetricsContext())
        await session.commit()
        await engine.ingest(session, spatial_events=[_enter()], ctx=MetricsContext())
        await session.commit()
        total = (await session.execute(select(func.sum(MetricSample.value)).where(MetricSample.metric_type == "zone_entries", MetricSample.bucket == "minute"))).scalar()
        ledger = (await session.execute(select(func.count()).select_from(MetricLedger))).scalar()
    assert total == 1
    assert ledger and ledger >= 1


@pytest.mark.asyncio
async def test_deleting_ledger_allows_replay_to_double_count(db) -> None:
    engine = MetricsEngine()
    async with db() as session:
        await engine.ingest(session, spatial_events=[_enter()], ctx=MetricsContext())
        await session.commit()
        await session.execute(delete(MetricLedger))
        await session.commit()
    engine = MetricsEngine()
    async with db() as session:
        await engine.ingest(session, spatial_events=[_enter()], ctx=MetricsContext())
        await session.commit()
        total = (await session.execute(select(func.sum(MetricSample.value)).where(MetricSample.metric_type == "zone_entries", MetricSample.bucket == "minute"))).scalar()
    assert total == 2
