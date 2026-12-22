"""Live RTSP camera endpoints: connection test, status/diagnostics, start/stop, preview frame.

Security: every route requires the normal Bearer token (media included - the frontend fetches the
preview frame as an authenticated blob). Raw camera credentials are never returned or logged.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_db
from app.adapters.models import Camera
from app.core.config import get_settings
from app.core.deps import CurrentUser, get_current_user
from app.core.timestamps import to_utc_z
from app.core.errors import AppError, NotFoundError, ValidationAppError
from app.domain.live import vision_gateway as vg
from app.domain.live.camera_config import (
    config_fingerprint,
    connection_for,
    effective_detection_fps,
    is_rtsp,
    masked_url,
    validate_rtsp_input,
)

logger = logging.getLogger("app.live.api")

router = APIRouter(prefix="/api/v1/cameras", tags=["live-cameras"])

_PROBE_SLOTS = asyncio.Semaphore(2)  # bound concurrent connection tests


def require_live_enabled() -> None:
    if not get_settings().is_feature_enabled("live_video"):
        raise AppError("מצלמות חיות כבויות בהגדרות המערכת", code="live_disabled", status_code=403)


def get_manager(request: Request):
    manager = getattr(request.app.state, "live_manager", None)
    if manager is None:
        raise AppError("מנוע המצלמות החיות אינו פעיל", code="live_unavailable", status_code=503)
    return manager


async def apply_live_state(request: Request, camera: Camera) -> None:
    """Make the runtime match the persisted ``enabled`` flag (idempotent, no duplicate workers)."""
    manager = getattr(request.app.state, "live_manager", None)
    if manager is None or not is_rtsp(camera):
        return
    if camera.enabled:
        await manager.start_camera(camera, fingerprint=config_fingerprint(camera))
    else:
        await manager.stop_camera(camera.id)


async def _rtsp_camera(db: AsyncSession, camera_id: str) -> Camera:
    camera = await db.get(Camera, camera_id)
    if camera is None:
        raise NotFoundError("מצלמה לא נמצאה")
    if not is_rtsp(camera):
        raise ValidationAppError("המצלמה אינה מצלמת RTSP")
    return camera


# --------------------------------------------------------------------------- connection test
class RtspTestRequest(BaseModel):
    rtsp_url: str | None = Field(default=None, max_length=2048)
    rtsp_username: str | None = Field(default=None, max_length=256)
    rtsp_password: str | None = Field(default=None, max_length=256)
    camera_id: str | None = Field(default=None, max_length=64)  # test a saved camera (stored credentials)


@router.post("/rtsp/test")
async def test_rtsp_connection(
    body: RtspTestRequest,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """One bounded, user-initiated connection test. Never scans or discovers devices."""
    require_live_enabled()
    secrets: tuple[str | None, ...] = ()
    if body.camera_id and not body.rtsp_url:
        camera = await _rtsp_camera(db, body.camera_id)
        conn = connection_for(camera)
        if conn is None:
            raise ValidationAppError("לא הוגדרה כתובת RTSP")
        url, secrets, shown = conn.url, conn.secrets, masked_url(camera)
    else:
        if not body.rtsp_url:
            raise ValidationAppError("יש להזין כתובת RTSP")
        parsed = validate_rtsp_input(body.rtsp_url)
        user = body.rtsp_username or parsed.username
        pwd = body.rtsp_password or parsed.password
        url = parsed.with_credentials(user, pwd)
        secrets = (user, pwd)
        shown = vg.mask_rtsp_url(body.rtsp_url)

    probe_error = vg.rtsp_probe_error_type()
    t0 = time.perf_counter()
    async with _PROBE_SLOTS:
        try:
            info = await asyncio.to_thread(vg.probe_rtsp_stream, url, timeout=8.0)
        except probe_error as exc:
            return {
                "ok": False,
                "code": exc.code,
                "message_he": vg.rtsp_error_message_he(exc.code),
                "url": shown,
                "latency_ms": round((time.perf_counter() - t0) * 1000.0),
            }
        except Exception as exc:  # never leak details (may contain the URL)
            logger.warning("rtsp_test_failed err=%s", type(exc).__name__)
            return {
                "ok": False,
                "code": "internal_error",
                "message_he": vg.rtsp_error_message_he("internal_error"),
                "url": shown,
                "latency_ms": round((time.perf_counter() - t0) * 1000.0),
            }
    return {
        "ok": True,
        "code": None,
        "message_he": "החיבור הצליח",
        "url": shown,
        "width": info["width"],
        "height": info["height"],
        "fps": info["fps"],
        "codec": info["codec"],
        "latency_ms": round((time.perf_counter() - t0) * 1000.0),
    }


# --------------------------------------------------------------------------- status
@router.get("/{camera_id}/live")
async def get_live_status(
    camera_id: str,
    request: Request,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    camera = await _rtsp_camera(db, camera_id)
    manager = getattr(request.app.state, "live_manager", None)
    worker = manager.get(camera_id) if manager is not None else None
    base: dict[str, Any] = {
        "camera_id": camera.id,
        "enabled": camera.enabled,
        "running": worker is not None,
        "status": camera.status,
        "rtsp_url_masked": masked_url(camera),
        "has_credentials": bool(camera.username_encrypted or camera.password_encrypted),
        "detection_fps_configured": effective_detection_fps(camera),
        "clips_supported": False,
        "clip_unavailable_reason": "live_source_no_recorder",
        "checked_at": to_utc_z(datetime.now(UTC)),
    }
    if worker is None:
        base.update(
            connection_state="disabled" if not camera.enabled else "offline",
            received_fps=0.0,
            detection_fps_actual=0.0,
            frame_age_sec=None,
            last_frame_unix=None,
            last_error=None,
        )
        return base
    base.update(worker.diagnostics())
    try:
        from app.domain.evidence.buffer import buffer_registry

        if buffer_registry().get(camera_id) is not None:
            base["clips_supported"] = True
            base["clip_unavailable_reason"] = None
    except Exception:
        pass
    return base


# --------------------------------------------------------------------------- start / stop analysis
@router.post("/{camera_id}/live/start")
async def start_live(
    camera_id: str,
    request: Request,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    require_live_enabled()
    camera = await _rtsp_camera(db, camera_id)
    manager = get_manager(request)
    camera.enabled = True
    camera.updated_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(camera)
    await manager.start_camera(camera, fingerprint=config_fingerprint(camera))
    return {"camera_id": camera.id, "enabled": True, "running": manager.get(camera.id) is not None}


@router.post("/{camera_id}/live/stop")
async def stop_live(
    camera_id: str,
    request: Request,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    camera = await _rtsp_camera(db, camera_id)
    manager = get_manager(request)
    camera.enabled = False
    camera.updated_at = datetime.now(UTC)
    await db.commit()
    await manager.stop_camera(camera.id)
    return {"camera_id": camera.id, "enabled": False, "running": False}


# --------------------------------------------------------------------------- preview
@router.get("/{camera_id}/live/frame.jpg")
async def live_frame(
    camera_id: str,
    request: Request,
    overlay: int = Query(default=0, ge=0, le=1),
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Latest decoded frame as JPEG (re-uses the analysis decoder; rate-limited; authenticated)."""
    manager = getattr(request.app.state, "live_manager", None)
    worker = manager.get(camera_id) if manager is not None else None
    if worker is None:
        await _rtsp_camera(db, camera_id)
        raise NotFoundError("אין תמונה חיה: הניתוח אינו פעיל")
    res = await asyncio.to_thread(worker.preview_jpeg, overlay=bool(overlay))
    if res is None:
        raise NotFoundError("עדיין לא התקבלה תמונה מהמצלמה")
    data, seq, age = res
    return Response(
        content=data,
        media_type="image/jpeg",
        headers={
            "Cache-Control": "no-store",
            "X-VL-Frame-Seq": str(seq),
            "X-VL-Frame-Age-Ms": str(int(age * 1000)),
        },
    )


@router.get("/{camera_id}/live/spatial-diagnostics")
async def live_spatial_diagnostics(
    camera_id: str,
    request: Request,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Developer-only spatial diagnostics for the last analyzed live frame."""
    require_live_enabled()
    camera = await _rtsp_camera(db, camera_id)
    manager = get_manager(request)
    worker = manager.get(camera_id)
    if worker is None:
        raise NotFoundError("אין אבחון מרחבי: הניתוח אינו פעיל")
    from sqlalchemy import select

    from app.adapters.models import Line, Zone

    zones = (
        await db.execute(select(Zone).where(Zone.camera_id == camera_id, Zone.enabled.is_(True)))
    ).scalars().all()
    lines = (
        await db.execute(select(Line).where(Line.camera_id == camera_id, Line.enabled.is_(True)))
    ).scalars().all()
    diag = dict(getattr(worker, "_last_spatial_diag", None) or {})
    diag["camera_id"] = camera.id
    diag["zones"] = [
        {"id": z.id, "name": z.name, "points": z.points_json}
        for z in zones
        if z.kind == "polygon"
    ]
    diag["lines"] = [
        {
            "id": ln.id,
            "name": ln.name,
            "points": ln.points_json,
            "label_a_to_b": ln.label_a_to_b,
            "label_b_to_a": ln.label_b_to_a,
        }
        for ln in lines
    ]
    return diag


__all__ = ["router", "apply_live_state"]
