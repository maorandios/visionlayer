"""Timestamp contract: stored UTC instants serialize with Z and keep their clock fields."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from app.adapters.db import get_session_factory
from app.adapters.models import Event
from app.api.event_serializers import event_to_payload
from app.core.timestamps import assume_utc, parse_timestamp, to_utc_z
from app.domain.metrics.windows import resolve_window
from app.domain.rules.schedule import is_within_schedule


def test_naive_utc_clock_fields_gain_z_without_shifting():
    naive = datetime(2026, 12, 22, 6, 27, 16, 760180)
    assert to_utc_z(naive) == "2026-12-22T06:27:16.760180Z"
    assert assume_utc(naive).astimezone(ZoneInfo("Asia/Jerusalem")).strftime("%H:%M") == "08:27"


def test_israel_winter_and_summer_offsets():
    winter = parse_timestamp("2026-12-22T06:27:16.760180Z")
    summer = parse_timestamp("2026-07-01T06:27:16Z")
    assert winter is not None and summer is not None
    assert winter.astimezone(ZoneInfo("Asia/Jerusalem")).strftime("%H:%M") == "08:27"
    assert summer.astimezone(ZoneInfo("Asia/Jerusalem")).strftime("%H:%M") == "09:27"


def test_israel_dst_day_lengths():
    spring = resolve_window(preset="today", start=None, end=None, now=datetime(2026, 3, 27, 10, 0, tzinfo=UTC))
    fall = resolve_window(preset="today", start=None, end=None, now=datetime(2026, 10, 25, 10, 0, tzinfo=UTC))
    assert spring.start is not None and spring.end is not None
    assert fall.start is not None and fall.end is not None
    # today ends at min(next midnight, now), so measure the local midnights directly.
    jerusalem = ZoneInfo("Asia/Jerusalem")
    spring_start = datetime(2026, 3, 27, 0, 0, tzinfo=jerusalem)
    spring_end = datetime(2026, 3, 28, 0, 0, tzinfo=jerusalem)
    fall_start = datetime(2026, 10, 25, 0, 0, tzinfo=jerusalem)
    fall_end = datetime(2026, 10, 26, 0, 0, tzinfo=jerusalem)
    assert (spring_end.astimezone(UTC) - spring_start.astimezone(UTC)).total_seconds() == 23 * 3600
    assert (fall_end.astimezone(UTC) - fall_start.astimezone(UTC)).total_seconds() == 25 * 3600
    assert spring.start == spring_start.astimezone(UTC)
    assert fall.start == fall_start.astimezone(UTC)


def test_today_and_yesterday_use_jerusalem_midnight():
    now = datetime(2026, 12, 21, 22, 30, tzinfo=UTC)  # 00:30 on Dec 22 in Jerusalem
    today = resolve_window(preset="today", start=None, end=None, now=now)
    yesterday = resolve_window(preset="yesterday", start=None, end=None, now=now)
    assert today.start == datetime(2026, 12, 21, 22, 0, tzinfo=UTC)
    assert yesterday.start == datetime(2026, 12, 20, 22, 0, tzinfo=UTC)
    assert yesterday.end == datetime(2026, 12, 21, 22, 0, tzinfo=UTC)


def test_rolling_windows_are_durations_not_local_offsets():
    now = datetime(2026, 12, 22, 6, 27, 16, tzinfo=UTC)
    window = resolve_window(preset="last_15m", start=None, end=None, now=now)
    assert window.start == datetime(2026, 12, 22, 6, 12, 16, tzinfo=UTC)
    hour = resolve_window(preset="last_1h", start=None, end=None, now=now)
    day = resolve_window(preset="last_24h", start=None, end=None, now=now)
    assert hour.start == datetime(2026, 12, 22, 5, 27, 16, tzinfo=UTC)
    assert day.start == datetime(2026, 12, 21, 6, 27, 16, tzinfo=UTC)


def test_rule_schedule_uses_jerusalem_wall_clock():
    schedule = {"from": "08:00", "to": "09:00", "days": [1]}  # Tuesday
    winter_inside = datetime(2026, 12, 22, 6, 27, tzinfo=UTC)  # 08:27 Tuesday
    winter_outside = datetime(2026, 12, 22, 5, 30, tzinfo=UTC)  # 07:30 Tuesday
    summer_inside = datetime(2026, 7, 7, 5, 27, tzinfo=UTC)  # 08:27 Tuesday
    assert is_within_schedule(winter_inside, schedule, timezone="Asia/Jerusalem") is True
    assert is_within_schedule(winter_outside, schedule, timezone="Asia/Jerusalem") is False
    assert is_within_schedule(summer_inside, schedule, timezone="Asia/Jerusalem") is True
    naive = datetime(2026, 12, 22, 6, 27)
    assert is_within_schedule(naive, schedule, timezone="Asia/Jerusalem") is True


def test_relative_video_seconds_are_not_rewritten():
    event = Event(
        id="evt_rel",
        camera_id="cam",
        rule_id="r",
        type="line_cross",
        severity="warning",
        object_class="car",
        started_at=datetime(2026, 12, 22, 6, 27, 16, 760180),
        created_at=datetime(2026, 12, 22, 6, 27, 16),
        state="new",
        payload_json={"trigger_at": "2026-12-22T06:27:16.760180", "trigger_timestamp_sec": 12.5},
        trigger_timestamp_sec=12.5,
    )
    payload = event_to_payload(event)
    assert payload["started_at"] == "2026-12-22T06:27:16.760180Z"
    assert payload["created_at"].endswith("Z")
    assert payload["payload"]["trigger_at"] == "2026-12-22T06:27:16.760180Z"
    assert payload["payload"]["trigger_timestamp_sec"] == 12.5
    assert payload["trigger_timestamp_sec"] == 12.5


@pytest.mark.asyncio
async def test_sqlite_naive_event_roundtrip_keeps_instant(client: AsyncClient, auth_headers: dict):
    stored = "2026-12-22 06:27:16.760180"
    async with get_session_factory()() as session:
        await session.execute(
            text(
                """
                INSERT INTO events (
                    id, camera_id, type, severity, started_at, state, payload_json, context_json,
                    created_at, media_status, revision
                ) VALUES (
                    'evt_ts_hist', 'cam_ts', 'line_cross', 'warning', :started, 'new', '{}', '{}',
                    :started, 'none', 1
                )
                """
            ),
            {"started": stored},
        )
        await session.commit()
        row = await session.get(Event, "evt_ts_hist")
        assert row is not None
        assert row.started_at.tzinfo is not None
        assert row.started_at.astimezone(UTC).strftime("%H:%M:%S") == "06:27:16"

    response = await client.get("/api/v1/events/evt_ts_hist", headers=auth_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["started_at"] == "2026-12-22T06:27:16.760180Z"
    evidence = await client.get("/api/v1/events/evt_ts_hist/evidence", headers=auth_headers)
    assert evidence.status_code == 200
    assert evidence.json()["event_at"] == "2026-12-22T06:27:16.760180Z"

    async with get_session_factory()() as session:
        raw = (await session.execute(text("select started_at from events where id='evt_ts_hist'"))).scalar_one()
        assert str(raw).startswith("2026-12-22 06:27:16")

    inside = await client.get(
        "/api/v1/events",
        headers=auth_headers,
        params={
            "created_from": "2026-12-22T06:00:00Z",
            "created_to": "2026-12-22T07:00:00Z",
            "as_list": "true",
        },
    )
    assert inside.status_code == 200
    inside_rows = inside.json()["items"] if isinstance(inside.json(), dict) else inside.json()
    assert any(row["id"] == "evt_ts_hist" for row in inside_rows)
    outside = await client.get(
        "/api/v1/events",
        headers=auth_headers,
        params={
            "created_from": "2026-12-22T08:00:00Z",
            "created_to": "2026-12-22T09:00:00Z",
            "as_list": "true",
        },
    )
    assert outside.status_code == 200
    outside_rows = outside.json()["items"] if isinstance(outside.json(), dict) else outside.json()
    assert all(row["id"] != "evt_ts_hist" for row in outside_rows)
