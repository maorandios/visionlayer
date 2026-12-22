"""Freeze historical event context at trigger time (Phase 3.3.5D.1)."""

from __future__ import annotations

from typing import Any

from app.domain.rules.engine import RuleMatch, RuleSnapshot, infer_trigger


def build_historical_context(
    *,
    camera_id: str,
    camera_name: str | None,
    match: RuleMatch,
    rule_snap: RuleSnapshot | None,
    object_class: str | None,
    object_family: str | None,
    zone_id: str | None,
    zone_name: str | None,
    line_id: str | None,
    line_name: str | None,
    geometry_points: list[Any] | None,
    geometry_revision: int | None = None,
    direction: str | None,
    confirmation_reason: str | None,
    trajectory: list[Any] | None,
    trigger_at_iso: str | None,
) -> dict[str, Any]:
    """Snapshot of names/geometry/conditions at event creation — never fabricated later."""
    conditions = dict(rule_snap.conditions) if rule_snap is not None else {}
    scenario_id = conditions.get("scenario_id")
    scenario_options = conditions.get("scenario_options")
    ctx: dict[str, Any] = {
        "camera_id": camera_id,
        "camera_name": camera_name,
        "rule_id": match.rule_id,
        "rule_name": match.rule_name,
        "scenario_id": scenario_id,
        "scenario_options": scenario_options,
        "trigger": infer_trigger(conditions) if conditions else match.spatial_event,
        "event_type": match.event_type,
        "severity": match.severity,
        "object_class": object_class,
        "object_family": object_family,
        "zone_id": zone_id,
        "zone_name": zone_name,
        "line_id": line_id,
        "line_name": line_name,
        "geometry_points": list(geometry_points) if geometry_points else None,
        "geometry_revision": geometry_revision,
        "direction": direction,
        "confirmation_reason": confirmation_reason,
        "trajectory": list(trajectory) if trajectory else None,
        "trigger_at": trigger_at_iso,
        "conditions": {
            k: conditions[k]
            for k in (
                "trigger",
                "zone_id",
                "line_id",
                "direction",
                "min_duration_seconds",
                "object_classes",
                "object_families",
                "schedule",
                "scenario_id",
                "scenario_options",
                "severity",
                "cooldown_seconds",
            )
            if k in conditions
        },
    }
    return {k: v for k, v in ctx.items() if v is not None}
