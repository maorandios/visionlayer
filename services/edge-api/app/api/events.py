"""Event list / get / lifecycle / media endpoints (Phase 3.3.5D.1)."""

from __future__ import annotations

import base64
import json
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_db
from app.adapters.models import Event
from app.api.event_broadcast import broadcast_event_updated
from app.api.event_serializers import activity_to_payload, event_to_payload
from app.api.schemas import (
    EventAckResponse,
    EventActivityResponse,
    EventAssignRequest,
    EventClaimRequest,
    EventCountsResponse,
    EventListResponse,
    EventNoteRequest,
    EventReconcileRequest,
    EventReconcileResponse,
    EventReopenRequest,
    EventResolveRequest,
    EventResponse,
)
from app.core.deps import CurrentUser, get_current_user
from app.core.errors import AppError, NotFoundError
from app.domain.events.lifecycle import EventLifecycleService, normalize_list_state
from app.adapters.models import EventEvidence
from app.domain.evidence.service import evidence_to_dict
from app.domain.evidence.storage import cleanup_expired_clips, storage_diagnostics
from app.domain.media.paths import (
    clip_file,
    original_snapshot_file,
    resolve_stored_media,
    snapshot_file,
    stored_media_escapes_root,
)

router = APIRouter(prefix="/api/v1/events", tags=["events"])


def _to_response(event: Event) -> EventResponse:
    return EventResponse(**event_to_payload(event))


def _encode_cursor(created_at: datetime, event_id: str) -> str:
    from app.core.timestamps import assume_utc

    stamped = assume_utc(created_at)
    raw = json.dumps({"c": stamped.isoformat() if stamped else "", "i": event_id})
    return base64.urlsafe_b64encode(raw.encode()).decode()


def _utc_julianday(value: datetime):
    """Compare SQLite timestamps as UTC instants across stored text formats."""
    from app.core.timestamps import assume_utc

    stamped = assume_utc(value)
    assert stamped is not None
    naive = stamped.replace(tzinfo=None)
    return func.julianday(naive.strftime("%Y-%m-%d %H:%M:%S.%f"))


def _decode_cursor(cursor: str) -> tuple[datetime, str]:
    try:
        raw = json.loads(base64.urlsafe_b64decode(cursor.encode()).decode())
        from app.core.timestamps import assume_utc

        parsed = assume_utc(datetime.fromisoformat(str(raw["c"]).replace("Z", "+00:00")))
        # SQLite stores UTC clock fields without an offset. Compare naive UTC.
        return parsed.replace(tzinfo=None), str(raw["i"])
    except Exception as exc:
        raise AppError("cursor לא תקין", code="invalid_cursor", status_code=400) from exc


def _apply_filters(
    stmt: Any,
    *,
    camera_id: str | None,
    state: str | None,
    severity: str | None,
    scenario_id: str | None,
    event_type: str | None,
    object_class: str | None,
    object_family: str | None,
    assigned_user_id: str | None,
    disposition: str | None,
    created_from: datetime | None,
    created_to: datetime | None,
    exclude_lab: bool = False,
) -> Any:
    if camera_id:
        stmt = stmt.where(Event.camera_id == camera_id)
    if state:
        stmt = stmt.where(Event.state == normalize_list_state(state))
    if severity:
        stmt = stmt.where(Event.severity == severity)
    if event_type:
        stmt = stmt.where(Event.type == event_type)
    if object_class:
        stmt = stmt.where(Event.object_class == object_class)
    if assigned_user_id:
        stmt = stmt.where(Event.assigned_user_id == assigned_user_id)
    if disposition:
        stmt = stmt.where(Event.resolution_disposition == disposition)
    if created_from:
        stmt = stmt.where(func.julianday(Event.created_at) >= _utc_julianday(created_from))
    if created_to:
        stmt = stmt.where(func.julianday(Event.created_at) <= _utc_julianday(created_to))
    if exclude_lab:
        stmt = stmt.where(Event.source_analysis_run_id.is_(None))
    # JSON filters (SQLite json_extract); best-effort for scenario / family.
    if scenario_id:
        stmt = stmt.where(
            func.json_extract(Event.context_json, "$.scenario_id") == scenario_id
        )
    if object_family:
        stmt = stmt.where(
            func.json_extract(Event.context_json, "$.object_family") == object_family
        )
    return stmt


@router.get("")
async def list_events(
    camera_id: str | None = Query(default=None),
    state: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    scenario_id: str | None = Query(default=None),
    event_type: str | None = Query(default=None, alias="type"),
    object_class: str | None = Query(default=None),
    object_family: str | None = Query(default=None),
    assigned_user_id: str | None = Query(default=None),
    disposition: str | None = Query(default=None),
    created_from: datetime | None = Query(default=None),
    created_to: datetime | None = Query(default=None),
    exclude_lab: bool = Query(default=False),
    sort: str = Query(default="created_at"),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = Query(default=None),
    # Legacy clients expect a bare list when no cursor/paging envelope is requested.
    as_list: bool = Query(default=True),
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EventListResponse | list[EventResponse]:
    stmt = select(Event)
    stmt = _apply_filters(
        stmt,
        camera_id=camera_id,
        state=state,
        severity=severity,
        scenario_id=scenario_id,
        event_type=event_type,
        object_class=object_class,
        object_family=object_family,
        assigned_user_id=assigned_user_id,
        disposition=disposition,
        created_from=created_from,
        created_to=created_to,
        exclude_lab=exclude_lab,
    )
    severity_priority = sort.strip().lower() in {"severity", "severity_desc", "priority"}
    if severity_priority:
        # critical > warning > info > other — then newest.
        sev_rank = case(
            (Event.severity == "critical", 0),
            (Event.severity == "warning", 1),
            (Event.severity == "info", 2),
            else_=3,
        )
        stmt = stmt.order_by(sev_rank.asc(), func.julianday(Event.created_at).desc(), Event.id.desc())
    else:
        # Deterministic newest-first with id tie-breaker.
        stmt = stmt.order_by(func.julianday(Event.created_at).desc(), Event.id.desc())
    if cursor:
        c_at, c_id = _decode_cursor(cursor)
        cursor_jd = _utc_julianday(c_at)
        stmt = stmt.where(
            (func.julianday(Event.created_at) < cursor_jd)
            | ((func.julianday(Event.created_at) == cursor_jd) & (Event.id < c_id))
        )
    stmt = stmt.limit(limit + 1)
    rows = list((await db.execute(stmt)).scalars().all())
    has_more = len(rows) > limit
    page = rows[:limit]
    items = [_to_response(e) for e in page]
    next_cursor = None
    if has_more and page:
        last = page[-1]
        next_cursor = _encode_cursor(last.created_at, last.id)
    if as_list and cursor is None and not any(
        [
            severity,
            scenario_id,
            event_type,
            object_class,
            object_family,
            assigned_user_id,
            disposition,
            created_from,
            created_to,
            exclude_lab,
            severity_priority,
        ]
    ):
        # Preserve historical FE contract: bare array.
        return items
    return EventListResponse(items=items, next_cursor=next_cursor, has_more=has_more)


@router.get("/counts", response_model=EventCountsResponse)
async def event_counts(
    camera_id: str | None = Query(default=None),
    state: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    created_from: datetime | None = Query(default=None),
    created_to: datetime | None = Query(default=None),
    exclude_lab: bool = Query(default=False),
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EventCountsResponse:
    """Server-side totals. ``created_from`` / ``created_to`` limit alert activity windows.

    Counts are grouped in the database — callers must not derive a window total from a page.
    """
    stmt = select(Event.state, func.count()).group_by(Event.state)
    stmt = _apply_filters(
        stmt,
        camera_id=camera_id,
        state=state,
        severity=severity,
        scenario_id=None,
        event_type=None,
        object_class=None,
        object_family=None,
        assigned_user_id=None,
        disposition=None,
        created_from=created_from,
        created_to=created_to,
        exclude_lab=exclude_lab,
    )
    rows = (await db.execute(stmt)).all()
    by_state = {str(st): int(count) for st, count in rows}
    return EventCountsResponse(total=sum(by_state.values()), by_state=by_state)


@router.post("/reconcile", response_model=EventReconcileResponse)
async def reconcile_events(
    body: EventReconcileRequest,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EventReconcileResponse:
    stmt = select(Event).order_by(func.julianday(Event.created_at).desc(), Event.id.desc()).limit(body.limit)
    if body.since_created_at is not None:
        since_jd = _utc_julianday(body.since_created_at)
        if body.since_id:
            stmt = stmt.where(
                (func.julianday(Event.created_at) > since_jd)
                | ((func.julianday(Event.created_at) == since_jd) & (Event.id > body.since_id))
            )
        else:
            stmt = stmt.where(func.julianday(Event.created_at) > since_jd)
    rows = list((await db.execute(stmt)).scalars().all())
    events = [_to_response(e) for e in rows]
    stale: list[str] = []
    for item in body.known or []:
        eid = str(item.get("id") or "")
        rev = item.get("revision")
        if not eid or rev is None:
            continue
        row = await db.get(Event, eid)
        if row is None:
            stale.append(eid)
        elif int(row.revision or 1) != int(rev):
            stale.append(eid)
    return EventReconcileResponse(
        events=events,
        stale_ids=stale,
        server_time=datetime.now(UTC),
    )


@router.get("/storage/diagnostics")
async def event_storage_diagnostics(
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    return await storage_diagnostics(db)


@router.post("/storage/cleanup")
async def event_storage_cleanup(
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    if user.role != "admin":
        raise AppError("אין הרשאה", code="forbidden", status_code=403)
    return await cleanup_expired_clips(db)


@router.get("/{event_id}", response_model=EventResponse)
async def get_event(
    event_id: str,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EventResponse:
    event = await db.get(Event, event_id)
    if event is None:
        raise NotFoundError("אירוע לא נמצא")
    return _to_response(event)


@router.get("/{event_id}/activity", response_model=list[EventActivityResponse])
async def get_event_activity(
    event_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[EventActivityResponse]:
    svc = EventLifecycleService(db)
    rows = await svc.list_activity(event_id)
    return [EventActivityResponse(**activity_to_payload(r)) for r in rows]


@router.post("/{event_id}/claim", response_model=EventResponse)
async def claim_event(
    event_id: str,
    body: EventClaimRequest | None = None,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EventResponse:
    body = body or EventClaimRequest()
    svc = EventLifecycleService(db)
    event = await svc.claim(event_id, user, expected_revision=body.expected_revision)
    await db.commit()
    await db.refresh(event)
    payload = event_to_payload(event)
    await broadcast_event_updated(payload)
    return EventResponse(**payload)


@router.post("/{event_id}/assign", response_model=EventResponse)
async def assign_event(
    event_id: str,
    body: EventAssignRequest,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EventResponse:
    svc = EventLifecycleService(db)
    event = await svc.assign(
        event_id,
        user,
        assignee_user_id=body.assignee_user_id,
        note=body.note,
        expected_revision=body.expected_revision,
    )
    await db.commit()
    await db.refresh(event)
    payload = event_to_payload(event)
    await broadcast_event_updated(payload)
    return EventResponse(**payload)


@router.post("/{event_id}/notes", response_model=EventResponse)
async def add_event_note(
    event_id: str,
    body: EventNoteRequest,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EventResponse:
    svc = EventLifecycleService(db)
    event = await svc.add_note(
        event_id, user, text=body.text, expected_revision=body.expected_revision
    )
    await db.commit()
    await db.refresh(event)
    payload = event_to_payload(event)
    await broadcast_event_updated(payload)
    return EventResponse(**payload)


@router.post("/{event_id}/resolve", response_model=EventResponse)
async def resolve_event(
    event_id: str,
    body: EventResolveRequest,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EventResponse:
    svc = EventLifecycleService(db)
    event = await svc.resolve(
        event_id,
        user,
        disposition=body.disposition,
        reason=body.reason,
        expected_revision=body.expected_revision,
    )
    await db.commit()
    await db.refresh(event)
    payload = event_to_payload(event)
    await broadcast_event_updated(payload)
    return EventResponse(**payload)


@router.post("/{event_id}/reopen", response_model=EventResponse)
async def reopen_event(
    event_id: str,
    body: EventReopenRequest,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EventResponse:
    svc = EventLifecycleService(db)
    event = await svc.reopen(
        event_id, user, reason=body.reason, expected_revision=body.expected_revision
    )
    await db.commit()
    await db.refresh(event)
    payload = event_to_payload(event)
    await broadcast_event_updated(payload)
    return EventResponse(**payload)


@router.get("/{event_id}/evidence")
async def get_event_evidence(
    event_id: str,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict:
    event = await db.get(Event, event_id)
    if event is None:
        raise NotFoundError("אירוע לא נמצא")
    row = await db.get(EventEvidence, event_id)
    if row is None:
        from app.core.timestamps import to_utc_z
        from app.domain.evidence.availability import legacy_reason_code

        reason = None if event.clip_path else legacy_reason_code(event)
        return {
            "event_id": event.id,
            "camera_id": event.camera_id,
            "status": "ready" if event.clip_path else "unavailable",
            "clip_available": bool(event.clip_path),
            "legacy": True,
            "failure_reason": reason,
            "reason_code": reason,
            "event_at": to_utc_z(event.started_at),
            "context": dict(event.context_json or {}),
        }
    return evidence_to_dict(row)


@router.get("/{event_id}/snapshot")
async def get_event_snapshot(
    event_id: str,
    original: int = Query(default=0, ge=0, le=1),
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    if original:
        path = original_snapshot_file(event_id)
        if path.is_file():
            return FileResponse(path, media_type="image/jpeg", filename="snapshot_original.jpg")
    event = await db.get(Event, event_id)
    if event is None:
        raise NotFoundError("אירוע לא נמצא")
    stored = event.snapshot_path or event.thumbnail_path
    if stored_media_escapes_root(stored):
        raise AppError("תמונת האירוע אינה זמינה", code="event_media_unavailable", status_code=404)
    path = resolve_stored_media(stored) if stored else snapshot_file(event_id)
    if path is None or not path.is_file():
        path = snapshot_file(event_id)
    if not path.is_file():
        raise AppError(
            "תמונת האירוע אינה זמינה",
            code="event_media_unavailable",
            status_code=404,
        )
    return FileResponse(path, media_type="image/jpeg", filename="snapshot.jpg")


@router.get("/{event_id}/clip")
async def get_event_clip(
    event_id: str,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    event = await db.get(Event, event_id)
    if event is None:
        raise NotFoundError("אירוע לא נמצא")
    stored = event.clip_path
    if stored_media_escapes_root(stored):
        raise AppError("קליפ האירוע אינו זמין", code="event_media_unavailable", status_code=404)
    path = resolve_stored_media(stored) if stored else clip_file(event_id)
    if path is None or not path.is_file():
        path = clip_file(event_id)
    if not path.is_file():
        raise AppError(
            "קליפ האירוע אינו זמין",
            code="event_media_unavailable",
            status_code=404,
        )
    return FileResponse(path, media_type="video/mp4", filename="clip.mp4")


@router.get("/{event_id}/clip/download")
async def download_event_clip(
    event_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    if user.role not in {"admin", "supervisor", "operator"}:
        raise AppError("אין הרשאה להורדת הקליפ", code="forbidden", status_code=403)
    return await get_event_clip(event_id, user, db)


@router.patch("/{event_id}/acknowledge", response_model=EventAckResponse)
async def acknowledge_event(
    event_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> EventAckResponse:
    """Deprecated compatibility alias for claim — does not confirm a security threat."""
    svc = EventLifecycleService(db)
    event = await svc.legacy_acknowledge(event_id, user)
    await db.commit()
    await db.refresh(event)
    await broadcast_event_updated(event_to_payload(event))
    return EventAckResponse(id=event.id, state=event.state, revision=int(event.revision or 1))
