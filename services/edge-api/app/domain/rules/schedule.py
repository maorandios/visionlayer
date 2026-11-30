"""Schedule evaluation including ranges that cross midnight.

Wall-clock HH:MM windows are interpreted in the hub metrics timezone
(default Asia/Jerusalem), not raw UTC — otherwise Video Lab / AI Test
rules appear "broken" when local evening falls outside UTC daytime windows.
"""

from __future__ import annotations

from datetime import UTC, datetime, time
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def _parse_hhmm(value: str) -> time:
    hour_s, minute_s = value.split(":")
    return time(hour=int(hour_s), minute=int(minute_s))


def _local_now(now: datetime, timezone: str | None) -> datetime:
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    tz_name = (timezone or "Asia/Jerusalem").strip() or "Asia/Jerusalem"
    try:
        tz = ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        tz = UTC  # type: ignore[assignment]
    return now.astimezone(tz)


def is_within_schedule(
    now: datetime,
    schedule: dict[str, Any] | None,
    *,
    timezone: str | None = "Asia/Jerusalem",
) -> bool:
    """Return True if ``now`` is inside the schedule window in ``timezone``.

    Supports overnight windows (e.g. 22:00–06:00).
    Optional ``days``: weekday ints (Mon=0 … Sun=6) in the same local timezone.
    """
    if not schedule:
        return True

    local = _local_now(now, timezone)

    days = schedule.get("days")
    if days is not None and int(local.weekday()) not in {int(d) for d in days}:
        return False

    start = _parse_hhmm(str(schedule["from"]))
    end = _parse_hhmm(str(schedule["to"]))
    current = local.timetz().replace(tzinfo=None)

    if start == end:
        return True
    if start < end:
        return start <= current < end
    return current >= start or current < end
