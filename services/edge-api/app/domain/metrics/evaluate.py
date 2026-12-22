"""Evaluate one user-facing metric.

Missing, stale, or uncovered data stays null. A numeric zero is returned only when
the source of truth for that metric actually observed an empty result.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.models import Event, MetricCoverageInterval, MetricDwellSession, MetricOccupancySegment, MetricState
from app.domain.metrics.engine import VEHICLE_CLASSES, OccupancyState
from app.domain.metrics.queries import MetricFilters, summary
from app.domain.metrics.window_read import load_window_samples
from app.core.timestamps import to_utc_z
from app.domain.metrics.windows import previous_period, resolve_window

LIVE_TYPES = frozenset({"camera_objects_current", "occupancy_current", "dwell_active", "dwell_active_over"})
ALERT_TYPES = frozenset({"alerts_total", "alerts_by_severity", "alerts_by_rule"})
TREND_TYPES = frozenset({"activity_by_bucket", "peak_activity_period", "period_comparison"})
COUNT_ENGINE = {
    "entries": "line_crossings",
    "exits": "line_crossings",
    "line_crossings": "line_crossings",
    "zone_entries": "zone_entries",
    "zone_exits": "zone_exits",
    "objects_observed": "unique_objects",
    "movement_rate": "line_crossings",
}


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _classes(object_type: str | None) -> set[str] | None:
    if not object_type or object_type in {"any", "all"}:
        return None
    if object_type == "vehicle":
        return set(VEHICLE_CLASSES)
    if object_type == "person":
        return {"person"}
    return {object_type}


def _matches(cls: str | None, wanted: set[str] | None) -> bool:
    return wanted is None or (cls or "") in wanted


def _unit(metric_type: str) -> str:
    if metric_type in {"dwell_avg", "dwell_max", "dwell_active", "occupancy_above"}:
        return "seconds"
    if metric_type == "movement_rate":
        return "per_hour"
    if metric_type == "period_comparison":
        return "percent"
    if metric_type == "objects_observed":
        return "tracks"
    return "count"


def _engine_for(metric_type: str, zone_id: str | None, line_id: str | None) -> str:
    if metric_type in COUNT_ENGINE and metric_type not in TREND_TYPES and metric_type != "movement_rate":
        return COUNT_ENGINE[metric_type]
    if metric_type == "movement_rate":
        return "line_crossings" if line_id else "zone_entries" if zone_id else "unique_objects"
    if metric_type in TREND_TYPES:
        if line_id:
            return "line_crossings"
        if zone_id:
            return "zone_entries"
        return "unique_objects"
    if metric_type in {"dwell_avg", "dwell_max"}:
        return "dwell"
    if metric_type == "occupancy_peak":
        return "occupancy_peak"
    if metric_type == "occupancy_avg":
        return "occupancy_integral"
    return COUNT_ENGINE.get(metric_type, "unique_objects")


def _compare(
    current: float | None,
    previous: float | None,
    current_partial: bool,
    previous_partial: bool,
) -> dict[str, Any]:
    if current is None or previous is None:
        return {"previous": previous, "change_ratio": None, "reason": "אין ערך מלא להשוואה"}
    if current_partial or previous_partial:
        return {"previous": previous, "change_ratio": None, "reason": "כיסוי חלקי, בלי אחוז שינוי"}
    if previous == 0:
        return {"previous": previous, "change_ratio": None, "reason": "התקופה הקודמת היא אפס"}
    return {"previous": previous, "change_ratio": round((current - previous) / previous, 4), "reason": None}


async def evaluate_metric(
    session: AsyncSession,
    *,
    metric_type: str,
    camera_id: str,
    zone_id: str | None = None,
    line_id: str | None = None,
    object_type: str | None = None,
    direction: str | None = None,
    threshold: float | None = None,
    window: str = "last_15m",
    scope: str = "production",
    analysis_run_id: str | None = None,
    timezone: str = "Asia/Jerusalem",
    now: datetime | None = None,
    frame_fresh: bool | None = None,
    live_tracks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    now = _aware(now or datetime.now(UTC))
    resolved = resolve_window(preset=window, start=None, end=None, timezone=timezone, now=now)
    base: dict[str, Any] = {
        "metric_type": metric_type,
        "unit": _unit(metric_type),
        "window": window,
        "window_kind": resolved.kind,
        "requested_from": resolved.start,
        "requested_to": resolved.end,
        "value": None,
        "availability": "insufficient_data",
        "partial": False,
        "limitations": [],
        "series": [],
        "breakdown": [],
        "stats": {},
        "comparison": {"previous": None, "change_ratio": None, "reason": None},
        "coverage_seconds": None,
        "coverage_ratio": None,
        "resolution": None,
        "geometry": {"camera_id": camera_id, "zone_id": zone_id, "line_id": line_id},
    }

    if metric_type in LIVE_TYPES:
        return await _live(
            session,
            base,
            metric_type=metric_type,
            camera_id=camera_id,
            zone_id=zone_id,
            object_type=object_type,
            threshold=threshold,
            scope=scope,
            analysis_run_id=analysis_run_id,
            frame_fresh=frame_fresh,
            live_tracks=live_tracks or [],
            now=now,
        )
    if metric_type in ALERT_TYPES:
        return await _alerts(
            session,
            base,
            metric_type=metric_type,
            camera_id=camera_id,
            zone_id=zone_id,
            scope=scope,
            analysis_run_id=analysis_run_id,
        )
    if metric_type == "occupancy_above":
        return await _occupancy_above(
            session,
            base,
            camera_id=camera_id,
            zone_id=zone_id,
            object_type=object_type,
            threshold=threshold,
            scope=scope,
            analysis_run_id=analysis_run_id,
        )
    if metric_type == "dwell_completed_over":
        return await _dwell_over(
            session,
            base,
            camera_id=camera_id,
            zone_id=zone_id,
            object_type=object_type,
            threshold=threshold,
            scope=scope,
            analysis_run_id=analysis_run_id,
        )

    current = await _historical(
        session,
        base,
        metric_type=metric_type,
        camera_id=camera_id,
        zone_id=zone_id,
        line_id=line_id,
        object_type=object_type,
        direction=direction,
        scope=scope,
        analysis_run_id=analysis_run_id,
        series=True,
    )
    prev_start, prev_end = previous_period(resolved)
    if prev_start and prev_end and metric_type not in LIVE_TYPES:
        previous = await _historical(
            session,
            {**base, "requested_from": prev_start, "requested_to": prev_end, "series": [], "limitations": []},
            metric_type="activity_by_bucket" if metric_type == "period_comparison" else metric_type,
            camera_id=camera_id,
            zone_id=zone_id,
            line_id=line_id,
            object_type=object_type,
            direction=direction,
            scope=scope,
            analysis_run_id=analysis_run_id,
            series=False,
        )
        current_for_compare = current.get("stats", {}).get("underlying") if metric_type == "period_comparison" else current.get("value")
        if metric_type == "period_comparison":
            underlying = await _historical(
                session,
                {**base, "series": [], "limitations": []},
                metric_type="activity_by_bucket",
                camera_id=camera_id,
                zone_id=zone_id,
                line_id=line_id,
                object_type=object_type,
                direction=direction,
                scope=scope,
                analysis_run_id=analysis_run_id,
                series=False,
            )
            current_for_compare = underlying.get("value")
            current["partial"] = bool(underlying.get("partial"))
            current["coverage_seconds"] = underlying.get("coverage_seconds")
            current["coverage_ratio"] = underlying.get("coverage_ratio")
            current["limitations"] = list(underlying.get("limitations") or [])
        current["comparison"] = _compare(
            current_for_compare if isinstance(current_for_compare, (int, float)) else None,
            previous.get("value"),
            bool(current.get("partial")),
            bool(previous.get("partial")),
        )
        if metric_type == "period_comparison":
            ratio = current["comparison"]["change_ratio"]
            current["value"] = None if ratio is None else round(float(ratio) * 100, 1)
            current["unit"] = "percent"
            current["availability"] = "valid_historical" if ratio is not None else "insufficient_data"
            if ratio is None:
                current["limitations"] = list(current.get("limitations") or []) + [
                    current["comparison"]["reason"] or "אין בסיס להשוואה"
                ]
            current["stats"] = {
                **(current.get("stats") or {}),
                "current": current_for_compare,
                "previous": previous.get("value"),
            }
    return current


def _filters(
    base: dict[str, Any],
    *,
    camera_id: str,
    zone_id: str | None,
    line_id: str | None,
    object_type: str | None,
    direction: str | None,
    scope: str,
    analysis_run_id: str | None,
) -> MetricFilters:
    object_class = None if object_type in {None, "any", "all"} else object_type
    direction_f = None if direction in {None, "any"} else direction
    return MetricFilters(
        scope=scope,
        analysis_run_id=analysis_run_id,
        start=base["requested_from"],
        end=base["requested_to"],
        camera_id=camera_id,
        zone_id=zone_id,
        line_id=line_id,
        object_class=object_class,
        direction=direction_f,
    )


def _point_value(engine: str, slot: dict[str, float]) -> float | None:
    if engine == "dwell":
        return round(slot["sum"] / slot["count"], 2) if slot["count"] else None
    if engine == "occupancy_integral":
        return round(slot["sum"] / slot["seconds"], 3) if slot["seconds"] else None
    if engine == "occupancy_peak":
        return slot["max"]
    return slot["value"]


def _series_from(samples: list[Any], engine: str) -> list[dict[str, Any]]:
    points: dict[str, dict[str, float]] = {}
    buckets: dict[str, str] = {}
    for row in samples:
        if row.metric_type != engine or row.bucket not in {"minute", "hour", "day"}:
            continue
        key = to_utc_z(row.bucket_start) or _aware(row.bucket_start).isoformat()
        slot = points.setdefault(key, {"value": 0.0, "count": 0.0, "sum": 0.0, "max": 0.0, "seconds": 0.0})
        slot["value"] += float(row.value or 0)
        slot["count"] += float(row.count or 0)
        slot["sum"] += float(row.sum_value or 0)
        slot["max"] = max(slot["max"], float(row.max_value or 0))
        if engine == "occupancy_integral":
            slot["seconds"] += float(row.value or 0)
        buckets[key] = row.bucket
    out: list[dict[str, Any]] = []
    previous_key = None
    previous_bucket = None
    for key in sorted(points):
        if previous_key is not None:
            gap = datetime.fromisoformat(key) - datetime.fromisoformat(previous_key)
            limit = timedelta(minutes=2) if previous_bucket == "minute" else timedelta(hours=2) if previous_bucket == "hour" else timedelta(days=2)
            if gap > limit:
                out.append({"t": previous_key, "value": None})
        out.append({"t": key, "value": _point_value(engine, points[key])})
        previous_key = key
        previous_bucket = buckets[key]
    return out


async def _historical(
    session: AsyncSession,
    base: dict[str, Any],
    *,
    metric_type: str,
    camera_id: str,
    zone_id: str | None,
    line_id: str | None,
    object_type: str | None,
    direction: str | None,
    scope: str,
    analysis_run_id: str | None,
    series: bool,
) -> dict[str, Any]:
    filters = _filters(
        base,
        camera_id=camera_id,
        zone_id=zone_id,
        line_id=line_id,
        object_type=object_type,
        direction=direction,
        scope=scope,
        analysis_run_id=analysis_run_id,
    )
    samples, quality = await load_window_samples(session, filters)
    data = await summary(session, filters)
    engine = _engine_for(metric_type, zone_id, line_id)
    availability = quality.availability
    partial = availability == "partial_coverage"
    value: float | None

    if metric_type == "dwell_avg":
        value = float(data["dwell"]["avg_seconds"]) if data["dwell"]["sessions"] else None
        if data["dwell"]["sessions"] == 0 and availability == "valid_historical":
            value = 0.0
    elif metric_type == "dwell_max":
        value = float(data["dwell"]["max_seconds"]) if data["dwell"]["sessions"] else (0.0 if availability == "valid_historical" else None)
    elif metric_type == "occupancy_avg":
        value = data.get("occupancy_avg")
        if value is None and availability == "insufficient_data":
            value = None
    elif metric_type == "occupancy_peak":
        peak = float(data["peak_occupancy"] or 0)
        value = peak if availability != "insufficient_data" or peak else None
    elif metric_type == "movement_rate":
        totals = data["totals"]
        count = float(totals["line_crossings"] if line_id else totals["zone_entries"] if zone_id else totals["unique_objects"])
        covered = quality.coverage_seconds
        start, end = base["requested_from"], base["requested_to"]
        requested = (end - start).total_seconds() if start and end else 0
        denom = covered if covered else (requested if availability == "valid_historical" else 0)
        if availability == "insufficient_data" and count == 0:
            value = None
        elif not denom:
            value = None
        else:
            value = round(count / (denom / 3600), 3)
            if partial:
                base = {**base, "limitations": list(base.get("limitations") or []) + ["הקצב מחושב רק על הזמן שנמדד"]}
    elif metric_type == "peak_activity_period":
        pts = [p for p in _series_from(samples, engine) if p["value"] is not None]
        value = None if not pts else float(max(pts, key=lambda p: float(p["value"] or 0))["value"])
    elif metric_type in TREND_TYPES or metric_type in COUNT_ENGINE or metric_type == "activity_by_bucket":
        key = {
            "line_crossings": "line_crossings",
            "zone_entries": "zone_entries",
            "zone_exits": "zone_exits",
            "unique_objects": "unique_objects",
        }.get(engine, "unique_objects")
        value = float(data["totals"].get(key, 0))
        if availability == "insufficient_data" and value == 0:
            value = None
    else:
        value = None

    if value == 0 and availability in {"insufficient_data", "unavailable"}:
        value = None

    out = dict(base)
    out["value"] = value
    out["partial"] = bool(partial and value is not None)
    if value is None:
        out["availability"] = availability if availability != "valid_historical" else "insufficient_data"
    elif partial:
        out["availability"] = "partial_coverage"
    else:
        out["availability"] = "valid_historical"
    out["limitations"] = list(base.get("limitations") or []) + list(quality.limitations)
    out["coverage_seconds"] = quality.coverage_seconds
    out["coverage_ratio"] = quality.coverage_ratio
    out["resolution"] = quality.resolution
    if metric_type == "peak_activity_period" and value is not None:
        pts = [p for p in _series_from(samples, engine) if p["value"] is not None]
        best = max(pts, key=lambda p: float(p["value"] or 0))
        out["stats"] = {"peak_at": best["t"], "peak_value": value}
    if series:
        out["series"] = _series_from(samples, engine)
        nums = [float(p["value"]) for p in out["series"] if p["value"] is not None]
        if nums:
            out["stats"] = {
                **(out.get("stats") or {}),
                "min": min(nums),
                "max": max(nums),
                "total": round(sum(nums), 3),
                "avg": round(sum(nums) / len(nums), 3),
            }
    if partial and value is not None:
        out["limitations"] = list(out["limitations"]) + ["הכיסוי חלקי. הערך אינו סכום של כל החלון."]
    return out


async def _coverage_seconds(
    session: AsyncSession,
    *,
    camera_id: str,
    scope: str,
    analysis_run_id: str | None,
    start: datetime,
    end: datetime,
) -> float:
    rows = (
        await session.execute(
            select(MetricCoverageInterval).where(
                MetricCoverageInterval.scope == scope,
                MetricCoverageInterval.camera_id == camera_id,
                MetricCoverageInterval.started_at < end,
            )
        )
    ).scalars().all()
    total = 0.0
    for row in rows:
        if analysis_run_id and row.analysis_run_id != analysis_run_id:
            continue
        if scope == "production" and row.analysis_run_id:
            continue
        lo = max(_aware(row.started_at), start)
        hi = min(_aware(row.ended_at or row.last_seen_at), end)
        if hi > lo:
            total += (hi - lo).total_seconds()
    return total


async def _occupancy_above(
    session: AsyncSession,
    base: dict[str, Any],
    *,
    camera_id: str,
    zone_id: str | None,
    object_type: str | None,
    threshold: float | None,
    scope: str,
    analysis_run_id: str | None,
) -> dict[str, Any]:
    if not zone_id or threshold is None:
        base["availability"] = "unavailable"
        base["limitations"].append("נדרשים אזור וסף תפוסה")
        return base
    start, end = base["requested_from"], base["requested_to"]
    stmt = select(MetricOccupancySegment).where(
        MetricOccupancySegment.scope == scope,
        MetricOccupancySegment.camera_id == camera_id,
        MetricOccupancySegment.zone_id == zone_id,
        MetricOccupancySegment.started_at < end,
        MetricOccupancySegment.ended_at > start,
    )
    if analysis_run_id:
        stmt = stmt.where(MetricOccupancySegment.analysis_run_id == analysis_run_id)
    rows = (await session.execute(stmt)).scalars().all()
    if not rows:
        base["availability"] = "insufficient_data"
        base["limitations"].append("אין מקטעי תפוסה בחלון. סף לא משוחזר מהיסטוריה ישנה.")
        return base
    wanted = _classes(object_type)
    seconds = 0.0
    series: dict[str, float] = {}
    for row in rows:
        lo = max(_aware(row.started_at), start)
        hi = min(_aware(row.ended_at), end)
        if hi <= lo:
            continue
        level = row.occupancy
        if wanted is not None:
            level = sum(int(v) for k, v in (row.counts_json or {}).items() if k in wanted)
        if level > threshold:
            dur = (hi - lo).total_seconds()
            seconds += dur
            key = lo.replace(second=0, microsecond=0).isoformat()
            series[key] = series.get(key, 0.0) + dur
    base["value"] = round(seconds, 1)
    base["availability"] = "valid_historical"
    base["series"] = [{"t": k, "value": round(v, 1)} for k, v in sorted(series.items())]
    covered = await _coverage_seconds(
        session, camera_id=camera_id, scope=scope, analysis_run_id=analysis_run_id, start=start, end=end
    )
    requested = (end - start).total_seconds()
    base["coverage_seconds"] = covered
    base["coverage_ratio"] = round(covered / requested, 4) if requested else None
    if covered and requested and covered < requested * 0.98:
        base["partial"] = True
        base["availability"] = "partial_coverage"
        base["limitations"].append("הכיסוי חלקי. משך הסף אינו סכום של כל החלון.")
    return base


async def _dwell_over(
    session: AsyncSession,
    base: dict[str, Any],
    *,
    camera_id: str,
    zone_id: str | None,
    object_type: str | None,
    threshold: float | None,
    scope: str,
    analysis_run_id: str | None,
) -> dict[str, Any]:
    if not zone_id or threshold is None:
        base["availability"] = "unavailable"
        base["limitations"].append("נדרשים אזור וסף שהייה")
        return base
    start, end = base["requested_from"], base["requested_to"]
    stmt = select(MetricDwellSession).where(
        MetricDwellSession.scope == scope,
        MetricDwellSession.camera_id == camera_id,
        MetricDwellSession.zone_id == zone_id,
        MetricDwellSession.completed.is_(True),
        MetricDwellSession.ended_at >= start,
        MetricDwellSession.ended_at < end,
    )
    if analysis_run_id:
        stmt = stmt.where(MetricDwellSession.analysis_run_id == analysis_run_id)
    rows = (await session.execute(stmt)).scalars().all()
    covered = await _coverage_seconds(
        session, camera_id=camera_id, scope=scope, analysis_run_id=analysis_run_id, start=start, end=end
    )
    if not rows and covered <= 0:
        base["value"] = None
        base["availability"] = "insufficient_data"
        base["limitations"].append("אין רשומות שהייה ואין כיסוי בחלון. סף לא משוחזר מסיכום ישן.")
        return base
    wanted = _classes(object_type)
    matched = [row for row in rows if _matches(row.object_class, wanted)]
    count = sum(1 for row in matched if row.duration_seconds > threshold)
    base["value"] = count
    requested = (end - start).total_seconds()
    base["coverage_seconds"] = covered
    base["coverage_ratio"] = round(covered / requested, 4) if requested else None
    if covered and requested and covered < requested * 0.98:
        base["partial"] = True
        base["availability"] = "partial_coverage"
        base["limitations"].append("הכיסוי חלקי. הספירה אינה סכום של כל החלון.")
    else:
        base["availability"] = "valid_historical"
    hours: dict[str, int] = {}
    for row in matched:
        if row.duration_seconds > threshold:
            key = _aware(row.ended_at).replace(minute=0, second=0, microsecond=0).isoformat()
            hours[key] = hours.get(key, 0) + 1
    base["series"] = [{"t": k, "value": v} for k, v in sorted(hours.items())]
    return base


async def _alerts(
    session: AsyncSession,
    base: dict[str, Any],
    *,
    metric_type: str,
    camera_id: str,
    zone_id: str | None,
    scope: str,
    analysis_run_id: str | None,
) -> dict[str, Any]:
    start, end = base["requested_from"], base["requested_to"]
    conds = [Event.camera_id == camera_id, Event.started_at >= start, Event.started_at < end]
    if scope == "production":
        conds.append(Event.source_analysis_run_id.is_(None))
    elif analysis_run_id:
        conds.append(Event.source_analysis_run_id == analysis_run_id)
    if zone_id:
        conds.append(Event.zone_id == zone_id)
    rows = (await session.execute(select(Event).where(and_(*conds)))).scalars().all()
    rows = [row for row in rows if not (row.payload_json or {}).get("synthetic")]
    if metric_type == "alerts_by_severity":
        buckets: dict[str, int] = {}
        for row in rows:
            key = row.severity or "unknown"
            buckets[key] = buckets.get(key, 0) + 1
        base["breakdown"] = [{"key": k, "value": v} for k, v in sorted(buckets.items())]
    if metric_type == "alerts_by_rule":
        buckets = {}
        for row in rows:
            key = str((row.context_json or {}).get("rule_name") or row.rule_id or "ללא חוק")
            buckets[key] = buckets.get(key, 0) + 1
        base["breakdown"] = [{"key": k, "value": v} for k, v in sorted(buckets.items(), key=lambda item: -item[1])]
    base["value"] = len(rows)
    base["availability"] = "valid_historical"
    hours: dict[str, int] = {}
    for row in rows:
        key = _aware(row.started_at).replace(minute=0, second=0, microsecond=0).isoformat()
        hours[key] = hours.get(key, 0) + 1
    base["series"] = [{"t": k, "value": v} for k, v in sorted(hours.items())]
    return base


async def _live(
    session: AsyncSession,
    base: dict[str, Any],
    *,
    metric_type: str,
    camera_id: str,
    zone_id: str | None,
    object_type: str | None,
    threshold: float | None,
    scope: str,
    analysis_run_id: str | None,
    frame_fresh: bool | None,
    live_tracks: list[dict[str, Any]],
    now: datetime,
) -> dict[str, Any]:
    if frame_fresh is not True:
        base["availability"] = "stale" if frame_fresh is False else "unavailable"
        base["limitations"].append("אין פריים עדכני. ערך חי אינו מוצג כאפס.")
        return base
    wanted = _classes(object_type)
    if metric_type == "camera_objects_current":
        seen: set[Any] = set()
        count = 0
        for track in live_tracks:
            tid = track.get("track_id")
            cls = str(track.get("class") or "")
            if tid is None or tid in seen or not _matches(cls, wanted):
                continue
            seen.add(tid)
            count += 1
        base["value"] = count
        base["availability"] = "live"
        return base

    if not zone_id:
        base["availability"] = "unavailable"
        base["limitations"].append("נדרש אזור")
        return base
    state_key = f"{scope}|{analysis_run_id or '-'}|occupancy|{camera_id}|{zone_id}"
    row = await session.get(MetricState, state_key)
    state = OccupancyState.from_json(row.value_json if row else None)
    if row is not None and not state.valid:
        base["availability"] = "stale"
        base["limitations"].append("התפוסה החיה אינה תקפה עד שהניתוח מתחדש")
        return base
    active = {tid: cls for tid, cls in state.active.items() if _matches(cls, wanted)}
    if metric_type == "occupancy_current":
        base["value"] = len(active)
        base["availability"] = "live"
        return base
    durations: list[float] = []
    missing_entry = False
    for tid in active:
        entered = state.entered_at.get(tid)
        if not entered:
            missing_entry = True
            continue
        try:
            started = datetime.fromisoformat(entered)
        except ValueError:
            missing_entry = True
            continue
        durations.append(max(0.0, (now - _aware(started)).total_seconds()))
    if metric_type == "dwell_active":
        if not active:
            base["value"] = 0
            base["availability"] = "live"
            return base
        if not durations:
            base["availability"] = "insufficient_data"
            base["limitations"].append("אין זמן כניסה שמור לשהייה הפעילה")
            return base
        base["value"] = round(max(durations), 1)
        base["availability"] = "live"
        if missing_entry:
            base["limitations"].append("חלק מהשוהים בלי זמן כניסה לא נכללו")
        return base
    if threshold is None:
        base["availability"] = "unavailable"
        base["limitations"].append("נדרש סף שהייה")
        return base
    if active and not durations and missing_entry:
        base["availability"] = "insufficient_data"
        base["limitations"].append("אין זמן כניסה שמור לשהייה הפעילה")
        return base
    base["value"] = sum(1 for seconds in durations if seconds > threshold)
    base["availability"] = "live"
    return base
