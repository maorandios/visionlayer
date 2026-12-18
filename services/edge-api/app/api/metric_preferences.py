"""Per-user metric display preferences. Browser data never overwrites existing server prefs."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_db
from app.adapters.models import Camera, MetricDefinition, MetricDisplayPref
from app.core.deps import CurrentUser, get_current_user
from app.core.errors import NotFoundError
from app.core.ids import new_id

router = APIRouter(tags=["metric-preferences"])


class PrefItem(BaseModel):
    metric_definition_id: str
    window_id: str = "last_15m"
    visible_on_canvas: bool = False
    display_order: int = 0
    chart_type: str = "kpi"


class PrefWrite(BaseModel):
    items: list[PrefItem] = Field(default_factory=list)


class PrefMigrate(BaseModel):
    camera_id: str
    items: list[PrefItem] = Field(default_factory=list)


def _out(row: MetricDisplayPref) -> dict:
    return {
        "metric_definition_id": row.metric_definition_id,
        "window_id": row.window_id,
        "visible_on_canvas": row.visible_on_canvas,
        "display_order": row.display_order,
        "chart_type": row.chart_type,
        "updated_at": row.updated_at,
    }


@router.get("/api/v1/cameras/{camera_id}/metric-preferences")
async def get_prefs(
    camera_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    if await db.get(Camera, camera_id) is None:
        raise NotFoundError("מצלמה לא נמצאה")
    rows = (
        await db.execute(
            select(MetricDisplayPref)
            .where(MetricDisplayPref.user_id == user.id, MetricDisplayPref.camera_id == camera_id)
            .order_by(MetricDisplayPref.display_order.asc())
        )
    ).scalars().all()
    return {"camera_id": camera_id, "source": "server", "items": [_out(r) for r in rows]}


@router.put("/api/v1/cameras/{camera_id}/metric-preferences")
async def put_prefs(
    camera_id: str,
    body: PrefWrite,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    if await db.get(Camera, camera_id) is None:
        raise NotFoundError("מצלמה לא נמצאה")
    existing = (
        await db.execute(
            select(MetricDisplayPref).where(
                MetricDisplayPref.user_id == user.id, MetricDisplayPref.camera_id == camera_id
            )
        )
    ).scalars().all()
    by_id = {row.metric_definition_id: row for row in existing}
    canvas = 0
    for item in body.items:
        definition = await db.get(MetricDefinition, item.metric_definition_id)
        if definition is None or definition.camera_id != camera_id:
            continue
        visible = item.visible_on_canvas and canvas < 5
        if visible:
            canvas += 1
        row = by_id.get(item.metric_definition_id)
        if row is None:
            row = MetricDisplayPref(
                id=new_id("mpref"),
                user_id=user.id,
                camera_id=camera_id,
                metric_definition_id=item.metric_definition_id,
            )
            db.add(row)
        row.window_id = item.window_id
        row.visible_on_canvas = visible
        row.display_order = item.display_order
        row.chart_type = item.chart_type
        row.updated_at = datetime.now(UTC)
    await db.commit()
    return await get_prefs(camera_id, user, db)


@router.post("/api/v1/metric-preferences/migrate")
async def migrate_prefs(
    body: PrefMigrate,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    """Import browser prefs only when this user has no server prefs for the camera."""
    if await db.get(Camera, body.camera_id) is None:
        raise NotFoundError("מצלמה לא נמצאה")
    existing = (
        await db.execute(
            select(MetricDisplayPref).where(
                MetricDisplayPref.user_id == user.id, MetricDisplayPref.camera_id == body.camera_id
            )
        )
    ).scalars().first()
    if existing is not None:
        return {"migrated": False, "reason": "server_preferences_exist"}
    await put_prefs(body.camera_id, PrefWrite(items=body.items), user, db)
    return {"migrated": True, "reason": "imported"}
