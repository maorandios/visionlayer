"""Metrics API — summary / timeseries / breakdown over persistent metric samples."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_db
from app.adapters.models import Camera, MetricDefinition
from app.api.metrics_schemas import (
    BreakdownBy,
    MetricBucket,
    MetricsBreakdownResponse,
    MetricScope,
    MetricsSummaryResponse,
    MetricsTimeseriesResponse,
    MetricType,
)
from app.core.deps import CurrentUser, get_current_user
from app.core.errors import NotFoundError
from app.domain.metrics import queries
from app.domain.metrics.definitions import threshold_from_params
from app.domain.metrics.evaluate import evaluate_metric
from app.domain.metrics.queries import MetricFilters

router = APIRouter(prefix="/api/v1/metrics", tags=["metrics"])


@router.get("/catalog")
async def metrics_catalog(_user: CurrentUser = Depends(get_current_user)) -> dict:
    from app.domain.metrics.catalog import catalog_payload

    return catalog_payload()


def _live_context(request: Request, camera_id: str) -> tuple[bool | None, list[dict[str, Any]]]:
    manager = getattr(request.app.state, "live_manager", None)
    worker = manager.get(camera_id) if manager is not None else None
    if worker is None:
        return None, []
    diag = worker.diagnostics() if hasattr(worker, "diagnostics") else {}
    age = diag.get("frame_age_sec")
    fresh = age is not None and 0 <= float(age) < 4
    tracks = list((getattr(worker, "_last_spatial_diag", None) or {}).get("tracks") or [])
    return fresh, tracks


async def _reading_for_definition(
    request: Request,
    db: AsyncSession,
    row: MetricDefinition,
    window: str | None,
) -> dict[str, Any]:
    from app.core.config import get_settings

    fresh, tracks = _live_context(request, row.camera_id)
    params = dict(row.params_json or {})
    chosen = window or str(params.get("window") or "last_15m")
    reading = await evaluate_metric(
        db,
        metric_type=row.metric_type,
        camera_id=row.camera_id,
        zone_id=row.zone_id,
        line_id=row.line_id,
        object_type=row.object_type,
        direction=row.direction,
        threshold=threshold_from_params(params),
        window=chosen,
        timezone=get_settings().metrics_timezone,
        frame_fresh=fresh,
        live_tracks=tracks,
    )
    reading["definition_id"] = row.id
    reading["name"] = row.name
    reading["object_type"] = row.object_type
    reading["params"] = params
    return reading


@router.get("/evaluate")
async def metrics_evaluate(
    request: Request,
    metric_type: str = Query(),
    camera_id: str = Query(),
    zone_id: str | None = Query(default=None),
    line_id: str | None = Query(default=None),
    object_type: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    threshold: float | None = Query(default=None),
    window: str = Query(default="last_15m"),
    scope: str = Query(default="production"),
    analysis_run_id: str | None = Query(default=None),
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    from app.core.config import get_settings

    if await db.get(Camera, camera_id) is None:
        raise NotFoundError("מצלמה לא נמצאה")
    fresh, tracks = _live_context(request, camera_id)
    return await evaluate_metric(
        db,
        metric_type=metric_type,
        camera_id=camera_id,
        zone_id=zone_id,
        line_id=line_id,
        object_type=object_type,
        direction=direction,
        threshold=threshold,
        window=window,
        scope=scope,
        analysis_run_id=analysis_run_id,
        timezone=get_settings().metrics_timezone,
        frame_fresh=fresh,
        live_tracks=tracks,
    )


@router.get("/readings")
async def metrics_readings(
    request: Request,
    camera_id: str = Query(),
    window: str | None = Query(default=None),
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if await db.get(Camera, camera_id) is None:
        raise NotFoundError("מצלמה לא נמצאה")
    rows = (
        await db.execute(
            select(MetricDefinition)
            .where(MetricDefinition.camera_id == camera_id)
            .order_by(MetricDefinition.display_order.asc(), MetricDefinition.created_at.asc())
        )
    ).scalars().all()
    items = [await _reading_for_definition(request, db, row, window) for row in rows]
    return {"camera_id": camera_id, "items": items}


def _filters(
    scope: MetricScope,
    analysis_run_id: str | None,
    from_: datetime | None,
    to: datetime | None,
    camera_id: str | None,
    zone_id: str | None,
    line_id: str | None,
    object_class: str | None,
    direction: str | None,
) -> MetricFilters:
    return MetricFilters(
        scope=scope,
        analysis_run_id=analysis_run_id or None,
        start=from_,
        end=to,
        camera_id=camera_id or None,
        zone_id=zone_id or None,
        line_id=line_id or None,
        object_class=object_class or None,
        direction=direction or None,
    )


@router.get("/summary", response_model=MetricsSummaryResponse, response_model_by_alias=True)
async def metrics_summary(
    scope: MetricScope = Query(default="production"),
    analysis_run_id: str | None = Query(default=None),
    from_: datetime | None = Query(default=None, alias="from"),
    to: datetime | None = Query(default=None),
    camera_id: str | None = Query(default=None),
    zone_id: str | None = Query(default=None),
    line_id: str | None = Query(default=None),
    object_class: str | None = Query(default=None, description="class or group: vehicle | person"),
    direction: str | None = Query(default=None),
    window: str | None = Query(default=None),
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MetricsSummaryResponse:
    if window:
        from app.core.config import get_settings
        from app.domain.metrics.windows import resolve_window

        resolved = resolve_window(
            preset=window,
            start=from_,
            end=to,
            timezone=get_settings().metrics_timezone,
        )
        from_ = resolved.start
        to = resolved.end
    f = _filters(scope, analysis_run_id, from_, to, camera_id, zone_id, line_id, object_class, direction)
    data = await queries.summary(db, f)
    if window and isinstance(data.get("quality"), dict):
        data["quality"]["window"] = window
        data["quality"]["window_kind"] = "rolling" if window.startswith("last_") else "calendar" if window in {"today", "yesterday"} else "custom"
    return MetricsSummaryResponse.model_validate(data)


@router.get("/timeseries", response_model=MetricsTimeseriesResponse)
async def metrics_timeseries(
    metric_type: MetricType = Query(default="zone_entries"),
    bucket: MetricBucket = Query(default="hour"),
    scope: MetricScope = Query(default="production"),
    analysis_run_id: str | None = Query(default=None),
    from_: datetime | None = Query(default=None, alias="from"),
    to: datetime | None = Query(default=None),
    camera_id: str | None = Query(default=None),
    zone_id: str | None = Query(default=None),
    line_id: str | None = Query(default=None),
    object_class: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MetricsTimeseriesResponse:
    f = _filters(scope, analysis_run_id, from_, to, camera_id, zone_id, line_id, object_class, direction)
    points = await queries.timeseries(db, f, metric_type=metric_type, bucket=bucket)
    return MetricsTimeseriesResponse(scope=scope, metric_type=metric_type, bucket=bucket, points=points)


@router.get("/breakdown", response_model=MetricsBreakdownResponse)
async def metrics_breakdown(
    metric_type: MetricType = Query(default="zone_entries"),
    by: BreakdownBy = Query(default="object_class"),
    scope: MetricScope = Query(default="production"),
    analysis_run_id: str | None = Query(default=None),
    from_: datetime | None = Query(default=None, alias="from"),
    to: datetime | None = Query(default=None),
    camera_id: str | None = Query(default=None),
    zone_id: str | None = Query(default=None),
    line_id: str | None = Query(default=None),
    object_class: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MetricsBreakdownResponse:
    f = _filters(scope, analysis_run_id, from_, to, camera_id, zone_id, line_id, object_class, direction)
    items = await queries.breakdown(db, f, metric_type=metric_type, by=by)
    return MetricsBreakdownResponse(scope=scope, metric_type=metric_type, by=by, items=items)
