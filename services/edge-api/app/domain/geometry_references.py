"""Read-only helpers: which Rules / MetricDefinitions reference a zone or line.

Used by DELETE protection (409) and the geometry-health report. Nothing here mutates data.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.models import Line, MetricDefinition, Rule, Zone

GeometryKind = Literal["zone", "line"]


@dataclass(frozen=True, slots=True)
class GeometryReferences:
    rule_ids: tuple[str, ...]
    metric_ids: tuple[str, ...]

    @property
    def rules_count(self) -> int:
        return len(self.rule_ids)

    @property
    def metrics_count(self) -> int:
        return len(self.metric_ids)

    @property
    def total(self) -> int:
        return self.rules_count + self.metrics_count


def _key(kind: GeometryKind) -> str:
    return "zone_id" if kind == "zone" else "line_id"


async def find_geometry_references(
    db: AsyncSession, kind: GeometryKind, geometry_id: str
) -> GeometryReferences:
    """Rules (conditions_json) and MetricDefinitions that point at the zone/line id."""
    key = _key(kind)
    rules = (await db.execute(select(Rule))).scalars().all()
    rule_ids = tuple(
        r.id for r in rules if (r.conditions_json or {}).get(key) == geometry_id
    )
    column = MetricDefinition.zone_id if kind == "zone" else MetricDefinition.line_id
    metric_ids = tuple(
        (await db.execute(select(MetricDefinition.id).where(column == geometry_id))).scalars().all()
    )
    return GeometryReferences(rule_ids=rule_ids, metric_ids=metric_ids)


def conflict_message_he(kind: GeometryKind, refs: GeometryReferences) -> str:
    noun = "האזור" if kind == "zone" else "הקו"
    return (
        f"לא ניתן למחוק את {noun}: הוא בשימוש "
        f"ב-{refs.rules_count} חוקים וב-{refs.metrics_count} מדדים. "
        "יש להסיר או לעדכן אותם קודם."
    )


def conflict_details(kind: GeometryKind, geometry_id: str, refs: GeometryReferences) -> dict[str, Any]:
    return {
        "kind": kind,
        "id": geometry_id,
        "rules_count": refs.rules_count,
        "metrics_count": refs.metrics_count,
        "rule_ids": list(refs.rule_ids),
        "metric_ids": list(refs.metric_ids),
    }


async def geometry_health(db: AsyncSession, camera_id: str) -> dict[str, Any]:
    """Orphan geometry (unused) and dangling references. Never modifies data."""
    zones = list((await db.execute(select(Zone).where(Zone.camera_id == camera_id))).scalars().all())
    lines = list((await db.execute(select(Line).where(Line.camera_id == camera_id))).scalars().all())
    rules = list((await db.execute(select(Rule))).scalars().all())
    metrics = list(
        (
            await db.execute(select(MetricDefinition).where(MetricDefinition.camera_id == camera_id))
        )
        .scalars()
        .all()
    )

    all_zone_ids = set((await db.execute(select(Zone.id))).scalars().all())
    all_line_ids = set((await db.execute(select(Line.id))).scalars().all())
    cam_zone_ids = {z.id for z in zones}
    cam_line_ids = {ln.id for ln in lines}

    used_zone_ids: set[str] = set()
    used_line_ids: set[str] = set()
    for r in rules:
        c = r.conditions_json or {}
        if c.get("zone_id"):
            used_zone_ids.add(str(c["zone_id"]))
        if c.get("line_id"):
            used_line_ids.add(str(c["line_id"]))
    for m in metrics:
        if m.zone_id:
            used_zone_ids.add(m.zone_id)
        if m.line_id:
            used_line_ids.add(m.line_id)

    orphans: list[dict[str, Any]] = []
    for z in zones:
        if z.id not in used_zone_ids:
            orphans.append({"kind": "zone", "id": z.id, "name": z.name})
    for ln in lines:
        if ln.id not in used_line_ids:
            orphans.append({"kind": "line", "id": ln.id, "name": ln.name})

    dangling: list[dict[str, Any]] = []
    for r in rules:
        c = r.conditions_json or {}
        rule_cam = c.get("camera_id")
        for kind, key, cam_ids, all_ids in (
            ("zone", "zone_id", cam_zone_ids, all_zone_ids),
            ("line", "line_id", cam_line_ids, all_line_ids),
        ):
            gid = c.get(key)
            if not gid:
                continue
            if rule_cam == camera_id:
                missing = gid not in cam_ids
            elif not rule_cam:
                # Camera-less rule: only flag when the geometry exists nowhere.
                missing = gid not in all_ids
            else:
                continue
            if missing:
                dangling.append(
                    {
                        "source": "rule",
                        "rule_id": r.id,
                        "rule_name": r.name,
                        "camera_id": rule_cam,
                        "kind": kind,
                        "missing_id": gid,
                    }
                )
    for m in metrics:
        for kind, gid, cam_ids in (
            ("zone", m.zone_id, cam_zone_ids),
            ("line", m.line_id, cam_line_ids),
        ):
            if gid and gid not in cam_ids:
                dangling.append(
                    {
                        "source": "metric_definition",
                        "metric_id": m.id,
                        "metric_name": m.name,
                        "camera_id": camera_id,
                        "kind": kind,
                        "missing_id": gid,
                    }
                )

    return {
        "camera_id": camera_id,
        "orphans": orphans,
        "dangling_rule_refs": dangling,
    }
