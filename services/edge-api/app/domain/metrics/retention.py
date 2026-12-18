"""Bounded metric retention. Hour and day rows are written at ingest, so deleting finer rows does not roll up again."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.models import MetricDwellSession, MetricOccupancySegment, MetricSample

DEFAULT_MINUTE_DAYS = 7
DEFAULT_HOUR_DAYS = 90
DEFAULT_DAY_DAYS = 365
BATCH = 500


async def apply_retention(
    session: AsyncSession,
    *,
    now: datetime | None = None,
    minute_days: int = DEFAULT_MINUTE_DAYS,
    hour_days: int = DEFAULT_HOUR_DAYS,
    day_days: int = DEFAULT_DAY_DAYS,
    enabled: bool = False,
) -> dict[str, int]:
    """Delete expired aggregate rows in bounded batches.

    Disabled by default so development and validation never delete operational data.
    Ledger rows are kept: they are the idempotency record and are not rebuilt from samples.
    """
    if not enabled:
        return {"minute": 0, "hour": 0, "day": 0, "segments": 0, "dwell_sessions": 0, "skipped": 1}
    now = now or datetime.now(UTC)
    deleted = {
        "minute": await _delete_bucket(session, "minute", now - timedelta(days=minute_days)),
        "hour": await _delete_bucket(session, "hour", now - timedelta(days=hour_days)),
        "day": await _delete_bucket(session, "day", now - timedelta(days=day_days)),
        "segments": await _delete_before(session, MetricOccupancySegment, MetricOccupancySegment.ended_at, now - timedelta(days=hour_days)),
        "dwell_sessions": await _delete_before(session, MetricDwellSession, MetricDwellSession.ended_at, now - timedelta(days=day_days)),
        "skipped": 0,
    }
    return deleted


async def _delete_bucket(session: AsyncSession, bucket: str, cutoff: datetime) -> int:
    total = 0
    while True:
        ids = (
            await session.execute(
                select(MetricSample.id)
                .where(MetricSample.bucket == bucket, MetricSample.bucket_start < cutoff)
                .limit(BATCH)
            )
        ).scalars().all()
        if not ids:
            break
        await session.execute(delete(MetricSample).where(MetricSample.id.in_(list(ids))))
        total += len(ids)
        if len(ids) < BATCH:
            break
    return total


async def _delete_before(session: AsyncSession, model, column, cutoff: datetime) -> int:
    total = 0
    while True:
        ids = (await session.execute(select(model.id).where(column < cutoff).limit(BATCH))).scalars().all()
        if not ids:
            break
        await session.execute(delete(model).where(model.id.in_(list(ids))))
        total += len(ids)
        if len(ids) < BATCH:
            break
    return total
