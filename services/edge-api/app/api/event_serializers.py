"""Serialize ORM events for API and WebSocket payloads."""

from __future__ import annotations

from typing import Any

from app.adapters.models import Event, EventActivity
from app.api.schemas import EventActivityResponse, EventResponse


def event_to_payload(event: Event) -> dict[str, Any]:
    snap = bool(event.snapshot_path or event.thumbnail_path)
    clip = bool(event.clip_path)
    model = EventResponse(
        id=event.id,
        camera_id=event.camera_id,
        rule_id=event.rule_id,
        type=event.type,
        severity=event.severity,
        object_class=event.object_class,
        track_id=event.track_id,
        zone_id=event.zone_id,
        confidence=event.confidence,
        started_at=event.started_at,
        ended_at=event.ended_at,
        state=event.state,
        message_he=event.message_he,
        payload=dict(event.payload_json or {}),
        created_at=event.created_at,
        media_status=event.media_status or "none",
        trigger_timestamp_sec=event.trigger_timestamp_sec,
        source_analysis_run_id=event.source_analysis_run_id,
        has_snapshot=snap,
        has_clip=clip,
        revision=int(getattr(event, "revision", None) or 1),
        assigned_user_id=getattr(event, "assigned_user_id", None),
        first_acknowledged_at=getattr(event, "first_acknowledged_at", None),
        first_response_at=getattr(event, "first_response_at", None),
        resolved_at=getattr(event, "resolved_at", None),
        resolved_by_user_id=getattr(event, "resolved_by_user_id", None),
        resolution_disposition=getattr(event, "resolution_disposition", None),
        resolution_reason=getattr(event, "resolution_reason", None),
        context=dict(getattr(event, "context_json", None) or {}),
    )
    return model.model_dump(mode="json")


def activity_to_payload(row: EventActivity) -> dict[str, Any]:
    model = EventActivityResponse(
        id=row.id,
        event_id=row.event_id,
        actor_user_id=row.actor_user_id,
        actor_username=row.actor_username,
        actor_origin=row.actor_origin,
        action=row.action,
        previous=dict(row.previous_json or {}),
        new=dict(row.new_json or {}),
        metadata=dict(row.metadata_json or {}),
        created_at=row.created_at,
    )
    return model.model_dump(mode="json")
