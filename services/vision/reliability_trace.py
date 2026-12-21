"""Bounded development-only reliability trace.

Disabled unless ``VL_RELIABILITY_TRACE`` is 1/true/yes. Production default is off.
The ring buffer keeps the newest records only.
"""

from __future__ import annotations

import os
from collections import deque
from typing import Any

_MAX = 400
_records: deque[dict[str, Any]] = deque(maxlen=_MAX)


def trace_enabled() -> bool:
    raw = (os.getenv("VL_RELIABILITY_TRACE") or "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def record(stage: str, **payload: Any) -> None:
    if not trace_enabled():
        return
    item = {"stage": str(stage)}
    item.update(payload)
    _records.append(item)


def snapshot() -> list[dict[str, Any]]:
    if not trace_enabled():
        return []
    return list(_records)


def clear() -> None:
    _records.clear()
