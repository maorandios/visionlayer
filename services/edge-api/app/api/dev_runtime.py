"""Development runtime diagnostics — verify benchmarks hit the live process."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, Request

from app.core.config import get_settings
from app.core.deps import CurrentUser, get_current_user
from app.core.errors import AppError
from app.domain.runtime_identity import runtime_diagnostics
from app.domain.semantic.resource_guards import guard_status

router = APIRouter(prefix="/api/v1/dev", tags=["dev-runtime"])


def _require_dev() -> None:
    settings = get_settings()
    if settings.environment.lower() not in {"development", "dev", "local", "test"}:
        raise AppError("זמין רק במצב פיתוח", code="dev_only", status_code=403)


@router.get("/runtime")
async def get_runtime(request: Request, _user: CurrentUser = Depends(get_current_user)) -> dict[str, Any]:
    _require_dev()
    out = runtime_diagnostics()
    manager = getattr(request.app.state, "live_manager", None)
    out["live_cameras"] = manager.diagnostics() if manager is not None else []
    out["resource_guards"] = guard_status()
    # Vector store status without crashing if locked/unreachable (no credentials exposed)
    try:
        from app.domain.semantic.vector_diagnostics import vector_db_status

        vdb = await asyncio.to_thread(vector_db_status)
        out["qdrant"] = {
            "mode": vdb.get("mode"),
            "url": (vdb.get("config") or {}).get("url"),
            "path": (vdb.get("config") or {}).get("local_path"),
            "ok": bool(vdb.get("connected")),
            "connection_latency_ms": vdb.get("connection_latency_ms"),
            "scene_vectors": vdb.get("scene_vectors"),
            "object_vectors": vdb.get("object_vectors"),
            "storage": vdb.get("storage"),
            "last_error": vdb.get("last_error"),
            "config_source": (vdb.get("config") or {}).get("config_source"),
        }
    except Exception as exc:
        out["qdrant"] = {"mode": "unknown", "ok": False, "error": str(exc)}
    return out
