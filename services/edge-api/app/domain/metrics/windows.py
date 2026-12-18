"""Rolling windows versus calendar periods. Timestamps stay UTC; boundaries use the metric timezone."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

ROLLING_PRESETS: dict[str, timedelta] = {
    "last_5m": timedelta(minutes=5),
    "last_15m": timedelta(minutes=15),
    "last_30m": timedelta(minutes=30),
    "last_1h": timedelta(hours=1),
    "last_24h": timedelta(hours=24),
    "last_7d": timedelta(days=7),
    "last_30d": timedelta(days=30),
}

CALENDAR_PRESETS = frozenset({"today", "yesterday"})
ALL_PRESETS = frozenset(ROLLING_PRESETS) | CALENDAR_PRESETS | frozenset({"custom"})


@dataclass(frozen=True, slots=True)
class ResolvedWindow:
    preset: str
    kind: str  # rolling | calendar | custom | unbounded
    start: datetime | None
    end: datetime | None
    timezone: str


def _tz(name: str) -> ZoneInfo | UTC:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        return UTC  # type: ignore[return-value]


def _aware(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def resolve_window(
    *,
    preset: str | None,
    start: datetime | None,
    end: datetime | None,
    timezone: str = "Asia/Jerusalem",
    now: datetime | None = None,
) -> ResolvedWindow:
    """Resolve a named window. Explicit from/to win when preset is custom or omitted with bounds."""
    now_utc = _aware(now or datetime.now(UTC))
    tz = _tz(timezone)
    local_now = now_utc.astimezone(tz)

    if preset in ROLLING_PRESETS:
        delta = ROLLING_PRESETS[preset]
        return ResolvedWindow(preset, "rolling", now_utc - delta, now_utc, timezone)

    if preset == "today":
        start_local = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
        end_local = start_local + timedelta(days=1)
        return ResolvedWindow(
            "today",
            "calendar",
            start_local.astimezone(UTC),
            min(end_local.astimezone(UTC), now_utc),
            timezone,
        )

    if preset == "yesterday":
        today_local = local_now.replace(hour=0, minute=0, second=0, microsecond=0)
        start_local = today_local - timedelta(days=1)
        return ResolvedWindow(
            "yesterday",
            "calendar",
            start_local.astimezone(UTC),
            today_local.astimezone(UTC),
            timezone,
        )

    if start is not None or end is not None or preset == "custom":
        return ResolvedWindow(
            preset or "custom",
            "custom",
            _aware(start) if start else None,
            _aware(end) if end else None,
            timezone,
        )

    return ResolvedWindow(preset or "unbounded", "unbounded", None, None, timezone)


def previous_period(window: ResolvedWindow) -> tuple[datetime | None, datetime | None]:
    """Equivalent previous window. Calendar yesterday's previous period is the day before."""
    if window.start is None or window.end is None:
        return None, None
    duration = window.end - window.start
    if duration.total_seconds() <= 0:
        return None, None
    return window.start - duration, window.start
