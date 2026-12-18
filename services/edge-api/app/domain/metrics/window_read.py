"""Read metric samples without double-counting minute, hour and day resolutions."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.domain.metrics.queries import MetricFilters

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.models import MetricCoverageInterval, MetricSample
from app.domain.metrics.engine import (
    METRIC_DWELL,
    METRIC_OCCUPANCY_INTEGRAL,
    METRIC_OCCUPANCY_PEAK,
    VEHICLE_CLASSES,
)

OBJECT_GROUPS: dict[str, frozenset[str]] = {
    "vehicle": VEHICLE_CLASSES,
    "person": frozenset({"person"}),
}


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)

BUCKET_LEN = {
    "minute": timedelta(minutes=1),
    "hour": timedelta(hours=1),
    "day": timedelta(days=1),
}


@dataclass
class WindowQuality:
    resolution: str
    available_from: datetime | None = None
    available_to: datetime | None = None
    coverage_seconds: float | None = None
    coverage_ratio: float | None = None
    availability: str = "insufficient_data"
    limitations: list[str] = field(default_factory=list)
    geometry_revisions: list[int] = field(default_factory=list)


def _bucket_end(start: datetime, bucket: str) -> datetime:
    start = _aware(start) or start
    if bucket == "day":
        # Day length follows the stored UTC instant; the next stored day start is authoritative
        # only when present. A 24h step is wrong across DST, so callers pass the next row when needed.
        return start + timedelta(days=1)
    return start + BUCKET_LEN[bucket]


def _overlaps(a0: datetime, a1: datetime, b0: datetime, b1: datetime) -> bool:
    return a0 < b1 and b0 < a1


async def load_window_samples(
    session: AsyncSession,
    f: MetricFilters,
    *,
    metric_type: str | None = None,
) -> tuple[list[MetricSample], WindowQuality]:
    """Return samples that may be summed for the requested window.

    Minute rows are used wherever they exist. An hour row is used only when the whole
    hour lies inside the window and no minute row covers that hour. A day row is used
    only when the whole day lies inside the window and neither finer rows cover it.
    Partial hourly buckets are never expanded into a short window.
    """
    start, end = _aware(f.start), _aware(f.end)
    quality = WindowQuality(resolution="hour")
    if start is None or end is None:
        rows = await _fetch(session, f, bucket="hour", metric_type=metric_type, start=start, end=end)
        quality.resolution = "hour"
        quality.availability = "valid_historical" if rows else "insufficient_data"
        if rows:
            quality.available_from = min(_aware(r.bucket_start) for r in rows)
            quality.available_to = max(_aware(r.bucket_start) for r in rows)
        quality.limitations.append("חלון לא הוגדר; הסיכום משתמש בדליים שעתיים.")
        return rows, quality

    minutes = await _fetch(session, f, bucket="minute", metric_type=metric_type, start=start - timedelta(minutes=1), end=end)
    hours = await _fetch(session, f, bucket="hour", metric_type=metric_type, start=start - timedelta(hours=1), end=end)
    days = await _fetch(session, f, bucket="day", metric_type=metric_type, start=start - timedelta(days=1), end=end)

    chosen: list[MetricSample] = []
    covered: list[tuple[datetime, datetime]] = []
    revisions: set[int] = set()

    for row in minutes:
        b0 = _aware(row.bucket_start)
        b1 = b0 + timedelta(minutes=1)
        if _overlaps(b0, b1, start, end):
            chosen.append(row)
            covered.append((max(b0, start), min(b1, end)))
            if row.geometry_revision is not None:
                revisions.add(int(row.geometry_revision))

    partial_hour = False
    for row in hours:
        b0 = _aware(row.bucket_start)
        b1 = b0 + timedelta(hours=1)
        if not _overlaps(b0, b1, start, end):
            continue
        fully_inside = b0 >= start and b1 <= end
        minute_covers = any(_overlaps(b0, b1, c0, c1) for c0, c1 in covered)
        if minute_covers:
            continue
        if fully_inside:
            chosen.append(row)
            covered.append((b0, b1))
            if row.geometry_revision is not None:
                revisions.add(int(row.geometry_revision))
        else:
            partial_hour = True

    for row in days:
        b0 = _aware(row.bucket_start)
        b1 = b0 + timedelta(days=1)
        if not (b0 >= start and b1 <= end):
            continue
        if any(_overlaps(b0, b1, c0, c1) for c0, c1 in covered):
            continue
        chosen.append(row)
        covered.append((b0, b1))
        if row.geometry_revision is not None:
            revisions.add(int(row.geometry_revision))

    resolutions = {row.bucket for row in chosen}
    if resolutions == {"minute"}:
        quality.resolution = "minute"
    elif resolutions == {"hour"}:
        quality.resolution = "hour"
    elif resolutions == {"day"}:
        quality.resolution = "day"
    elif resolutions:
        quality.resolution = "mixed"
    else:
        quality.resolution = "none"

    if chosen:
        quality.available_from = min(_aware(r.bucket_start) for r in chosen)
        quality.available_to = max(_bucket_end(_aware(r.bucket_start), r.bucket) for r in chosen)
    quality.geometry_revisions = sorted(revisions)

    if partial_hour:
        quality.limitations.append(
            "חלק מהחלון נופל על דלי שעתי חלקי שאין לו נתוני דקה. הדלי השעתי לא נכלל במלואו."
        )

    coverage = await coverage_seconds(session, f, start, end)
    requested = max((end - start).total_seconds(), 0.0)
    quality.coverage_seconds = coverage
    if coverage is not None and requested > 0:
        quality.coverage_ratio = round(min(coverage / requested, 1.0), 4)

    if not chosen and (coverage or 0) <= 0:
        quality.availability = "insufficient_data"
    elif partial_hour or (quality.coverage_ratio is not None and quality.coverage_ratio < 0.999):
        quality.availability = "partial_coverage"
    else:
        quality.availability = "valid_historical"
    if not chosen and partial_hour:
        quality.availability = "partial_coverage"
    return chosen, quality


async def _fetch(
    session: AsyncSession,
    f: MetricFilters,
    *,
    bucket: str,
    metric_type: str | None,
    start: datetime | None,
    end: datetime | None,
) -> list[MetricSample]:
    conds = [MetricSample.scope == f.scope, MetricSample.bucket == bucket]
    if metric_type:
        conds.append(MetricSample.metric_type == metric_type)
    if f.analysis_run_id:
        conds.append(MetricSample.analysis_run_id == f.analysis_run_id)
    if f.camera_id:
        conds.append(MetricSample.camera_id == f.camera_id)
    if f.zone_id:
        conds.append(MetricSample.zone_id == f.zone_id)
    if f.line_id:
        conds.append(MetricSample.line_id == f.line_id)
    if f.direction:
        conds.append(MetricSample.direction == f.direction)
    if f.object_class:
        group = OBJECT_GROUPS.get(f.object_class)
        if group:
            conds.append(MetricSample.object_class.in_(sorted(group)))
        else:
            conds.append(MetricSample.object_class == f.object_class)
    if start is not None:
        conds.append(MetricSample.bucket_start >= start)
    if end is not None:
        conds.append(MetricSample.bucket_start < end)
    result = await session.execute(select(MetricSample).where(and_(*conds)))
    return list(result.scalars().all())


async def coverage_seconds(
    session: AsyncSession, f: MetricFilters, start: datetime, end: datetime
) -> float | None:
    if not f.camera_id:
        return None
    conds = [
        MetricCoverageInterval.scope == f.scope,
        MetricCoverageInterval.camera_id == f.camera_id,
        MetricCoverageInterval.started_at < end,
    ]
    if f.analysis_run_id:
        conds.append(MetricCoverageInterval.analysis_run_id == f.analysis_run_id)
    rows = (await session.execute(select(MetricCoverageInterval).where(and_(*conds)))).scalars().all()
    if not rows:
        return None
    total = 0.0
    for row in rows:
        a0 = _aware(row.started_at)
        a1 = _aware(row.ended_at) or _aware(row.last_seen_at)
        lo = max(a0, start)
        hi = min(a1, end)
        if hi > lo:
            total += (hi - lo).total_seconds()
    return round(total, 3)


def aggregate_rows(rows: list[MetricSample]) -> dict[str, Any]:
    totals = {
        "zone_entries": 0.0,
        "zone_exits": 0.0,
        "line_crossings": 0.0,
        "unique_objects": 0.0,
    }
    dwell_sessions = 0
    dwell_total = 0.0
    dwell_max = 0.0
    peak = 0.0
    integral_seconds = 0.0
    integral_occ_seconds = 0.0
    by_class: dict[str, dict[str, float]] = {}
    for row in rows:
        metric = row.metric_type
        if metric in totals:
            totals[metric] += float(row.value or 0.0)
            cls = row.object_class or "unknown"
            entry = by_class.setdefault(cls, {k: 0.0 for k in totals})
            entry[metric] += float(row.value or 0.0)
        elif metric == METRIC_DWELL:
            dwell_sessions += int(row.count or 0)
            dwell_total += float(row.sum_value or 0.0)
            dwell_max = max(dwell_max, float(row.max_value or 0.0))
        elif metric == METRIC_OCCUPANCY_PEAK:
            peak = max(peak, float(row.max_value or 0.0))
        elif metric == METRIC_OCCUPANCY_INTEGRAL:
            integral_seconds += float(row.value or 0.0)
            integral_occ_seconds += float(row.sum_value or 0.0)
            peak = max(peak, float(row.max_value or 0.0))
    avg_occ = round(integral_occ_seconds / integral_seconds, 3) if integral_seconds else None
    return {
        "totals": totals,
        "dwell_sessions": dwell_sessions,
        "dwell_total": dwell_total,
        "dwell_max": dwell_max,
        "peak": peak,
        "occupancy_avg": avg_occ,
        "occupancy_covered_seconds": integral_seconds,
        "by_class": by_class,
    }
