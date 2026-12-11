"""Authoritative process identity for Phase 2.4 benchmark targeting."""

from __future__ import annotations

import os
import time
from typing import Any


_STARTED_AT = time.time()
_BUILD_ID = os.environ.get("VL_BUILD_ID") or f"local-{int(_STARTED_AT)}"


def runtime_diagnostics() -> dict[str, Any]:
    import sys

    from app.core.config import get_settings

    settings = get_settings()
    return {
        "service": "edge-api",
        "version": settings.app_version,
        "build_id": _BUILD_ID,
        "pid": os.getpid(),
        "python": sys.executable,
        "port_env": os.environ.get("VL_RUNTIME_PORT"),
        "started_at_unix": _STARTED_AT,
        "uptime_sec": round(time.time() - _STARTED_AT, 1),
        "environment": settings.environment,
        "semantic_data_dir": getattr(settings, "semantic_data_dir", None),
        "authoritative": True,
    }
