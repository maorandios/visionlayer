"""Read-only geometry health report (orphan zones/lines, dangling rule references)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_db
from app.adapters.models import Camera
from app.core.deps import CurrentUser, get_current_user
from app.core.errors import NotFoundError
from app.domain.geometry_references import geometry_health

router = APIRouter(tags=["geometry"])


@router.get("/api/v1/cameras/{camera_id}/geometry-health")
async def get_geometry_health(
    camera_id: str,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """``{orphans: [...], dangling_rule_refs: [...]}`` — never modifies data."""
    if await db.get(Camera, camera_id) is None:
        raise NotFoundError("מצלמה לא נמצאה")
    return await geometry_health(db, camera_id)
