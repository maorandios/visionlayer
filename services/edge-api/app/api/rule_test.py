"""Draft rule test mode: try an UNSAVED rule against a live camera without side effects.

Nothing here creates Events, updates ``Rule.last_triggered_at``, broadcasts, or writes metrics.
Detections are the ones the live worker already produced (no extra inference).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_db
from app.adapters.models import Camera
from app.api.live import get_manager
from app.api.rules import _conditions_dict, _validate_references
from app.api.schemas import (
    RuleTestMatch,
    RuleTestStartRequest,
    RuleTestStartResponse,
    RuleTestStatusResponse,
    RuleTestStopRequest,
)
from app.core.deps import CurrentUser, get_current_user
from app.core.errors import NotFoundError, ValidationAppError

router = APIRouter(prefix="/api/v1/cameras/{camera_id}/rule-test", tags=["rule-test"])


def _status_response(data: dict[str, Any] | None) -> RuleTestStatusResponse:
    if data is None:
        return RuleTestStatusResponse(active=False)
    matches_raw = data.get("matches") or []
    matches: list[RuleTestMatch] = []
    for m in matches_raw:
        try:
            matches.append(RuleTestMatch(**m) if isinstance(m, dict) else m)
        except Exception:
            continue
    return RuleTestStatusResponse(
        active=bool(data["active"]),
        session_id=data.get("session_id"),
        started_at=data.get("started_at"),
        expires_at=data.get("expires_at"),
        matches=matches,
        match_count=int(data.get("match_count", 0)),
        stale_stop_ignored=data.get("stale_stop_ignored"),
        stale_session=data.get("stale_session"),
        active_session_id=data.get("active_session_id"),
    )


@router.post("/start", response_model=RuleTestStartResponse)
async def start_rule_test(
    camera_id: str,
    body: RuleTestStartRequest,
    request: Request,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> RuleTestStartResponse:
    if await db.get(Camera, camera_id) is None:
        raise NotFoundError("מצלמה לא נמצאה")
    manager = get_manager(request)

    conditions = _conditions_dict(body.conditions)
    cond_camera = conditions.get("camera_id")
    if cond_camera and cond_camera != camera_id:
        raise ValidationAppError(
            "חוק לא תקין", details={"errors": ["החוק שייך למצלמה אחרת"]}
        )
    conditions["camera_id"] = camera_id
    errors = await _validate_references(db, conditions)
    if errors:
        raise ValidationAppError("חוק לא תקין", details={"errors": errors})

    session = manager.start_rule_test(
        camera_id,
        conditions=conditions,
        cooldown_seconds=body.cooldown_seconds,
        max_duration_seconds=body.max_duration_seconds,
    )
    return RuleTestStartResponse(
        session_id=session.session_id,
        expires_at=session.expires_at,
        camera_live=manager.get(camera_id) is not None,
    )


@router.get("/status", response_model=RuleTestStatusResponse)
async def rule_test_status(
    camera_id: str,
    request: Request,
    session_id: str | None = None,
    _user: CurrentUser = Depends(get_current_user),
) -> RuleTestStatusResponse:
    manager = get_manager(request)
    return _status_response(manager.get_rule_test_status(camera_id, session_id=session_id))


@router.post("/stop", response_model=RuleTestStatusResponse)
async def stop_rule_test(
    camera_id: str,
    request: Request,
    body: RuleTestStopRequest | None = None,
    _user: CurrentUser = Depends(get_current_user),
) -> RuleTestStatusResponse:
    manager = get_manager(request)
    session_id = body.session_id if body else None
    return _status_response(manager.stop_rule_test(camera_id, session_id=session_id))
