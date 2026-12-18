"""Geometry revision snapshots. Point edits create a new revision; old metrics keep the old one."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.models import GeometryRevision, Line, Zone


async def ensure_revision_snapshot(
    session: AsyncSession,
    *,
    kind: str,
    geometry_id: str,
    camera_id: str,
    name: str,
    points: list,
    revision: int,
) -> None:
    existing = await session.execute(
        select(GeometryRevision).where(
            GeometryRevision.geometry_kind == kind,
            GeometryRevision.geometry_id == geometry_id,
            GeometryRevision.revision == revision,
        )
    )
    if existing.scalar_one_or_none() is not None:
        return
    session.add(
        GeometryRevision(
            id=f"grev_{uuid.uuid4().hex[:16]}",
            geometry_kind=kind,
            geometry_id=geometry_id,
            camera_id=camera_id,
            revision=revision,
            name=name,
            points_json=list(points),
            created_at=datetime.now(UTC),
        )
    )


async def bump_zone_revision(session: AsyncSession, zone: Zone) -> int:
    current = int(zone.revision or 1)
    await ensure_revision_snapshot(
        session,
        kind="zone",
        geometry_id=zone.id,
        camera_id=zone.camera_id,
        name=zone.name,
        points=list(zone.points_json or []),
        revision=current,
    )
    zone.revision = current + 1
    await ensure_revision_snapshot(
        session,
        kind="zone",
        geometry_id=zone.id,
        camera_id=zone.camera_id,
        name=zone.name,
        points=list(zone.points_json or []),
        revision=zone.revision,
    )
    return zone.revision


async def bump_line_revision(session: AsyncSession, line: Line) -> int:
    current = int(line.revision or 1)
    await ensure_revision_snapshot(
        session,
        kind="line",
        geometry_id=line.id,
        camera_id=line.camera_id,
        name=line.name,
        points=list(line.points_json or []),
        revision=current,
    )
    line.revision = current + 1
    await ensure_revision_snapshot(
        session,
        kind="line",
        geometry_id=line.id,
        camera_id=line.camera_id,
        name=line.name,
        points=list(line.points_json or []),
        revision=line.revision,
    )
    return line.revision


async def current_revision(session: AsyncSession, *, zone_id: str | None, line_id: str | None) -> int | None:
    if zone_id:
        zone = await session.get(Zone, zone_id)
        return int(zone.revision or 1) if zone is not None else None
    if line_id:
        line = await session.get(Line, line_id)
        return int(line.revision or 1) if line is not None else None
    return None
