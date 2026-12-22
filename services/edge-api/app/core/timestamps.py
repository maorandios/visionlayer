"""UTC timestamp contract.

Absolute timestamps are UTC instants. SQLite commonly returns them naive;
historical VisionLayer writers stored UTC clock fields. Serialization adds an
explicit UTC designator and does not shift the stored instant.

Relative video positions (seconds from clip start) and monotonic durations are
not absolute timestamps and must not pass through this module.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.core.config import get_settings

_ABS_PAYLOAD_KEYS = frozenset(
    {
        "trigger_at",
        "event_at",
        "detected_at",
        "started_at",
        "ended_at",
        "created_at",
        "updated_at",
        "clip_start_at",
        "clip_end_at",
        "peak_at",
    }
)


def utc_now() -> datetime:
    return datetime.now(UTC)


def assume_utc(value: datetime | None) -> datetime | None:
    """Return an aware UTC datetime. Naive values keep their clock fields and gain UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def parse_timestamp(value: str | datetime | None) -> datetime | None:
    """Parse an API or SQLite timestamp. A missing timezone is interpreted as UTC."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return assume_utc(value)
    text = str(value).strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    if " " in text and "T" not in text:
        text = text.replace(" ", "T", 1)
    parsed = datetime.fromisoformat(text)
    return assume_utc(parsed)


def to_utc_z(value: datetime | str | None) -> str | None:
    """ISO 8601 UTC with a trailing Z. Does not change the instant."""
    parsed = parse_timestamp(value) if not isinstance(value, datetime) else assume_utc(value)
    if parsed is None:
        return None
    text = parsed.isoformat()
    if text.endswith("+00:00"):
        return text[: -len("+00:00")] + "Z"
    return text


def display_timezone_name() -> str:
    settings = get_settings()
    name = (getattr(settings, "display_timezone", None) or settings.metrics_timezone or "Asia/Jerusalem").strip()
    return name or "Asia/Jerusalem"


def display_zone() -> ZoneInfo:
    try:
        return ZoneInfo(display_timezone_name())
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("Asia/Jerusalem")


def normalize_payload_timestamps(payload: dict[str, Any] | None) -> dict[str, Any]:
    """Copy payload and mark known absolute timestamp strings as UTC Z.

    Numeric detection timestamps and relative video seconds stay unchanged.
    """
    if not payload:
        return {}
    out = dict(payload)
    for key, value in list(out.items()):
        if key in _ABS_PAYLOAD_KEYS and isinstance(value, str) and _looks_like_datetime(value):
            stamped = to_utc_z(value)
            if stamped:
                out[key] = stamped
        elif isinstance(value, dict):
            out[key] = normalize_payload_timestamps(value)
    return out


def _looks_like_datetime(value: str) -> bool:
    text = value.strip()
    return len(text) >= 19 and text[4] == "-" and text[7] == "-" and ("T" in text or " " in text)
