"""Serialize ORM events for API and WebSocket payloads."""

from __future__ import annotations

from typing import Any

from app.adapters.models import Event, EventActivity
from app.api.schemas import EventActivityResponse, EventResponse
from app.core.timestamps import assume_utc, normalize_payload_timestamps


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
        started_at=assume_utc(event.started_at),
        ended_at=assume_utc(event.ended_at),
        state=event.state,
        message_he=event.message_he,
        payload=normalize_payload_timestamps(dict(event.payload_json or {})),
        created_at=assume_utc(event.created_at),
        media_status=event.media_status or "none",
        trigger_timestamp_sec=event.trigger_timestamp_sec,
        source_analysis_run_id=event.source_analysis_run_id,
        has_snapshot=snap,
        has_clip=clip,
        revision=int(getattr(event, "revision", None) or 1),
        assigned_user_id=getattr(event, "assigned_user_id", None),
        first_acknowledged_at=assume_utc(getattr(event, "first_acknowledged_at", None)),
        first_response_at=assume_utc(getattr(event, "first_response_at", None)),
        resolved_at=assume_utc(getattr(event, "resolved_at", None)),
        resolved_by_user_id=getattr(event, "resolved_by_user_id", None),
        resolution_disposition=getattr(event, "resolution_disposition", None),
        resolution_reason=getattr(event, "resolution_reason", None),
        context=normalize_payload_timestamps(dict(getattr(event, "context_json", None) or {})),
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
        created_at=assume_utc(row.created_at),
    )
    return model.model_dump(mode="json")
