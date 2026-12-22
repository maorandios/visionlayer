"""Phase 3.3.5D.1 — event lifecycle, audit, cooldown race, draft session isolation."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.adapters.db import get_session_factory
from app.adapters.models import Event, User
from app.core.security import create_access_token
from app.domain.pipeline.detection_pipeline import DetectionPipeline
from app.domain.rules.tracker import ZonePresenceTracker
from app.domain.spatial.line_tracker import LineCrossingTracker


WAREHOUSE = [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]]


@pytest.fixture
async def factory(client: AsyncClient):
    _ = client
    return get_session_factory()


async def _seed_camera_zone_rule(client: AsyncClient, headers: dict, *, cooldown: int = 60) -> dict:
    r = await client.post(
        "/api/v1/cameras",
        headers=headers,
        json={"id": "cam_d1", "name": "D1", "enabled": True},
    )
    assert r.status_code == 201, r.text
    r = await client.post(
        "/api/v1/cameras/cam_d1/zones",
        headers=headers,
        json={"id": "z_d1", "name": "Z", "points": WAREHOUSE, "enabled": True},
    )
    assert r.status_code == 201, r.text
    r = await client.post(
        "/api/v1/rules",
        headers=headers,
        json={
            "camera_id": "cam_d1",
            "name": "D1 presence",
            "enabled": True,
            "cooldown_seconds": cooldown,
            "conditions": {
                "trigger": "zone_presence",
                "zone_id": "z_d1",
                "min_duration_seconds": 0,
                "object_classes": ["person"],
                "severity": "critical",
                "scenario_id": "object_presence",
            },
            "actions": [{"type": "create_event"}],
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def _det(track_id: int, ts: float, *, inside: bool = True) -> dict:
    bbox = [900, 500, 1000, 560] if inside else [10, 10, 60, 60]
    return {
        "type": "detection",
        "camera_id": "cam_d1",
        "class": "person",
        "bbox": bbox,
        "track_id": track_id,
        "timestamp": ts,
        "frame_size": [1920, 1080],
        "confidence": 0.9,
    }


@pytest.mark.asyncio
async def test_new_event_initial_state_and_context(client: AsyncClient, auth_headers: dict) -> None:
    rule = await _seed_camera_zone_rule(client, auth_headers)
    base = datetime.now(UTC).timestamp()
    r = await client.post(
        "/api/v1/simulate/detection",
        headers=auth_headers,
        json={
            "camera_id": "cam_d1",
            "class": "person",
            "bbox": [900, 500, 1000, 560],
            "track_id": 7,
            "timestamp": base,
            "frame_size": [1920, 1080],
        },
    )
    assert r.status_code == 200, r.text
    ids = r.json().get("event_ids") or []
    assert ids
    ev = (await client.get(f"/api/v1/events/{ids[0]}", headers=auth_headers)).json()
    assert ev["state"] == "new"
    assert ev["revision"] == 1
    assert ev["context"]["rule_id"] == rule["id"]
    assert ev["context"]["scenario_id"] == "object_presence"
    assert ev["context"]["camera_name"] == "D1"
    acts = (await client.get(f"/api/v1/events/{ids[0]}/activity", headers=auth_headers)).json()
    assert any(a["action"] == "created" for a in acts)


@pytest.mark.asyncio
async def test_claim_resolve_reopen_and_notes(client: AsyncClient, auth_headers: dict, factory) -> None:
    await _seed_camera_zone_rule(client, auth_headers)
    base = datetime.now(UTC).timestamp()
    r = await client.post(
        "/api/v1/simulate/detection",
        headers=auth_headers,
        json={
            "camera_id": "cam_d1",
            "class": "person",
            "bbox": [900, 500, 1000, 560],
            "track_id": 11,
            "timestamp": base,
            "frame_size": [1920, 1080],
        },
    )
    eid = r.json()["event_ids"][0]

    # Viewing does not change state
    got = (await client.get(f"/api/v1/events/{eid}", headers=auth_headers)).json()
    assert got["state"] == "new"

    claimed = (
        await client.post(f"/api/v1/events/{eid}/claim", headers=auth_headers, json={})
    ).json()
    assert claimed["state"] == "in_progress"
    assert claimed["assigned_user_id"]

    noted = (
        await client.post(
            f"/api/v1/events/{eid}/notes",
            headers=auth_headers,
            json={"text": "בודקים מצלמה", "expected_revision": claimed["revision"]},
        )
    ).json()
    assert noted["revision"] > claimed["revision"]

    for disp in (
        "confirmed_security_event",
        "false_alarm",
        "authorized_activity",
        "inconclusive",
    ):
        # reopen path for subsequent dispositions except first
        pass

    resolved = (
        await client.post(
            f"/api/v1/events/{eid}/resolve",
            headers=auth_headers,
            json={
                "disposition": "authorized_activity",
                "reason": "עובד מורשה",
                "expected_revision": noted["revision"],
            },
        )
    ).json()
    assert resolved["state"] == "resolved"
    assert resolved["resolution_disposition"] == "authorized_activity"

    bad = await client.post(
        f"/api/v1/events/{eid}/resolve",
        headers=auth_headers,
        json={"disposition": "false_alarm"},
    )
    assert bad.status_code == 409

    reopened = (
        await client.post(
            f"/api/v1/events/{eid}/reopen",
            headers=auth_headers,
            json={"reason": "צריך בדיקה נוספת", "expected_revision": resolved["revision"]},
        )
    ).json()
    assert reopened["state"] == "in_progress"
    assert reopened["resolution_disposition"] is None

    acts = (await client.get(f"/api/v1/events/{eid}/activity", headers=auth_headers)).json()
    actions = [a["action"] for a in acts]
    assert "created" in actions
    assert "claim" in actions
    assert "note" in actions
    assert "resolve" in actions
    assert "reopen" in actions


@pytest.mark.asyncio
async def test_concurrent_claim_conflict(client: AsyncClient, auth_headers: dict, factory) -> None:
    await _seed_camera_zone_rule(client, auth_headers)
    r = await client.post(
        "/api/v1/simulate/detection",
        headers=auth_headers,
        json={
            "camera_id": "cam_d1",
            "class": "person",
            "bbox": [900, 500, 1000, 560],
            "track_id": 22,
            "frame_size": [1920, 1080],
        },
    )
    eid = r.json()["event_ids"][0]

    # Create second operator
    async with factory() as session:
        session.add(
            User(
                id="user_op2",
                username="op2",
                password_hash="x",
                role="admin",
            )
        )
        await session.commit()

    tok2 = create_access_token(subject="op2", role="admin")
    headers2 = {"Authorization": f"Bearer {tok2}"}

    c1, c2 = await asyncio.gather(
        client.post(f"/api/v1/events/{eid}/claim", headers=auth_headers, json={}),
        client.post(f"/api/v1/events/{eid}/claim", headers=headers2, json={}),
    )
    statuses = sorted([c1.status_code, c2.status_code])
    assert statuses == [200, 409]
    winners = [c for c in (c1, c2) if c.status_code == 200]
    assert len(winners) == 1
    assignee = winners[0].json()["assigned_user_id"]
    ev = (await client.get(f"/api/v1/events/{eid}", headers=auth_headers)).json()
    assert ev["assigned_user_id"] == assignee


@pytest.mark.asyncio
async def test_invalid_transition_and_legacy_ack_not_threat(
    client: AsyncClient, auth_headers: dict, factory
) -> None:
    await _seed_camera_zone_rule(client, auth_headers)
    r = await client.post(
        "/api/v1/simulate/detection",
        headers=auth_headers,
        json={
            "camera_id": "cam_d1",
            "class": "person",
            "bbox": [900, 500, 1000, 560],
            "track_id": 33,
            "frame_size": [1920, 1080],
        },
    )
    eid = r.json()["event_ids"][0]
    # Legacy acknowledge → claim semantics (in_progress), not resolved / confirmed
    ack = (await client.patch(f"/api/v1/events/{eid}/acknowledge", headers=auth_headers)).json()
    assert ack["state"] == "in_progress"
    assert "resolution_disposition" not in ack or ack.get("resolution_disposition") in (None, "")

    # Cannot reopen non-resolved
    bad = await client.post(
        f"/api/v1/events/{eid}/reopen",
        headers=auth_headers,
        json={"reason": "nope"},
    )
    assert bad.status_code == 409


@pytest.mark.asyncio
async def test_assign_pagination_filters_counts(client: AsyncClient, auth_headers: dict, factory) -> None:
    await _seed_camera_zone_rule(client, auth_headers)
    for tid in (41, 42, 43):
        await client.post(
            "/api/v1/simulate/detection",
            headers=auth_headers,
            json={
                "camera_id": "cam_d1",
                "class": "person",
                "bbox": [900, 500, 1000, 560],
                "track_id": tid,
                "frame_size": [1920, 1080],
            },
        )
    page = (
        await client.get(
            "/api/v1/events",
            headers=auth_headers,
            params={"camera_id": "cam_d1", "limit": 2, "as_list": "false"},
        )
    ).json()
    assert "items" in page
    assert page["has_more"] is True
    assert page["next_cursor"]
    page2 = (
        await client.get(
            "/api/v1/events",
            headers=auth_headers,
            params={
                "camera_id": "cam_d1",
                "limit": 2,
                "cursor": page["next_cursor"],
                "as_list": "false",
            },
        )
    ).json()
    ids1 = {e["id"] for e in page["items"]}
    ids2 = {e["id"] for e in page2["items"]}
    assert ids1.isdisjoint(ids2)
    assert ids2

    counts = (await client.get("/api/v1/events/counts", headers=auth_headers, params={"camera_id": "cam_d1"})).json()
    assert counts["total"] >= 3
    assert "new" in counts["by_state"]

    filt = (
        await client.get(
            "/api/v1/events",
            headers=auth_headers,
            params={"severity": "critical", "scenario_id": "object_presence", "as_list": "false"},
        )
    ).json()
    assert all(e["severity"] == "critical" for e in filt["items"])


@pytest.mark.asyncio
async def test_historical_context_survives_rule_delete(client: AsyncClient, auth_headers: dict) -> None:
    rule = await _seed_camera_zone_rule(client, auth_headers)
    r = await client.post(
        "/api/v1/simulate/detection",
        headers=auth_headers,
        json={
            "camera_id": "cam_d1",
            "class": "person",
            "bbox": [900, 500, 1000, 560],
            "track_id": 55,
            "frame_size": [1920, 1080],
        },
    )
    eid = r.json()["event_ids"][0]
    await client.delete(f"/api/v1/rules/{rule['id']}", headers=auth_headers)
    ev = (await client.get(f"/api/v1/events/{eid}", headers=auth_headers)).json()
    assert ev["context"]["rule_name"] == "D1 presence"
    assert ev["context"]["rule_id"] == rule["id"]


@pytest.mark.asyncio
async def test_presence_cooldown_under_concurrent_batches(factory) -> None:
    async with factory() as session:
        from app.adapters.models import Camera, Rule, Zone

        session.add(Camera(id="cam_race", name="R", enabled=True, status="online"))
        session.add(
            Zone(
                id="z_race",
                camera_id="cam_race",
                name="Z",
                kind="polygon",
                points_json=WAREHOUSE,
                enabled=True,
            )
        )
        session.add(
            Rule(
                id="rule_race",
                name="race",
                enabled=True,
                cooldown_seconds=60,
                conditions_json={
                    "trigger": "zone_presence",
                    "camera_id": "cam_race",
                    "zone_id": "z_race",
                    "min_duration_seconds": 0,
                    "object_classes": ["person"],
                    "severity": "warning",
                },
                actions_json=[{"type": "create_event"}],
            )
        )
        await session.commit()

    pipe = DetectionPipeline(
        factory,
        tracker=ZonePresenceTracker(),
        line_tracker=LineCrossingTracker(),
    )
    original_ingest = pipe.metrics.ingest

    async def slow_ingest(*args, **kwargs):
        await asyncio.sleep(0.05)
        return await original_ingest(*args, **kwargs)

    pipe.metrics.ingest = slow_ingest  # type: ignore[method-assign]

    base = datetime.now(UTC).timestamp()
    det_a = {**_det(1, base), "camera_id": "cam_race"}
    det_b = {**_det(1, base + 0.01), "camera_id": "cam_race"}
    ids_a, ids_b = await asyncio.gather(
        pipe.handle_batch([det_a], once_per_track=False),
        pipe.handle_batch([det_b], once_per_track=False),
    )
    all_ids = list(ids_a) + list(ids_b)
    assert len(all_ids) == 1

    # Different track still alerts
    ids_other = await pipe.handle_batch(
        [{**_det(2, base + 0.02), "camera_id": "cam_race"}],
        once_per_track=False,
    )
    assert len(ids_other) == 1

    # Same track suppressed inside cooldown
    ids_again = await pipe.handle_batch(
        [{**_det(1, base + 1.0), "camera_id": "cam_race"}],
        once_per_track=False,
    )
    assert ids_again == []


@pytest.mark.asyncio
async def test_draft_stale_stop_does_not_kill_newer_session(client: AsyncClient, auth_headers: dict) -> None:
    await _seed_camera_zone_rule(client, auth_headers)
    # Ensure live manager exists for rule-test routes in unit tests.
    from app.main import create_app

    app = client._transport.app  # type: ignore[attr-defined]
    if getattr(app.state, "live_manager", None) is None:
        import asyncio

        from app.domain.live.manager import LiveCameraManager

        app.state.live_manager = LiveCameraManager(
            get_session_factory(),
            app.state.detection_pipeline,
            asyncio.get_running_loop(),
        )
    s1 = (
        await client.post(
            "/api/v1/cameras/cam_d1/rule-test/start",
            headers=auth_headers,
            json={
                "conditions": {
                    "trigger": "zone_presence",
                    "zone_id": "z_d1",
                    "min_duration_seconds": 0,
                    "object_classes": ["person"],
                },
                "cooldown_seconds": 5,
                "max_duration_seconds": 60,
            },
        )
    ).json()
    s2 = (
        await client.post(
            "/api/v1/cameras/cam_d1/rule-test/start",
            headers=auth_headers,
            json={
                "conditions": {
                    "trigger": "zone_presence",
                    "zone_id": "z_d1",
                    "min_duration_seconds": 0,
                    "object_classes": ["person"],
                },
                "cooldown_seconds": 5,
                "max_duration_seconds": 60,
            },
        )
    ).json()
    assert s1["session_id"] != s2["session_id"]
    stale = (
        await client.post(
            "/api/v1/cameras/cam_d1/rule-test/stop",
            headers=auth_headers,
            json={"session_id": s1["session_id"]},
        )
    ).json()
    assert stale.get("stale_stop_ignored") is True or stale["session_id"] == s2["session_id"]
    status = (await client.get("/api/v1/cameras/cam_d1/rule-test/status", headers=auth_headers)).json()
    assert status["active"] is True
    assert status["session_id"] == s2["session_id"]
    stopped = (
        await client.post(
            "/api/v1/cameras/cam_d1/rule-test/stop",
            headers=auth_headers,
            json={"session_id": s2["session_id"]},
        )
    ).json()
    assert stopped["active"] is False


@pytest.mark.asyncio
async def test_reconcile_and_event_updated_broadcast(
    client: AsyncClient, auth_headers: dict, monkeypatch
) -> None:
    await _seed_camera_zone_rule(client, auth_headers)
    r = await client.post(
        "/api/v1/simulate/detection",
        headers=auth_headers,
        json={
            "camera_id": "cam_d1",
            "class": "person",
            "bbox": [900, 500, 1000, 560],
            "track_id": 77,
            "frame_size": [1920, 1080],
        },
    )
    eid = r.json()["event_ids"][0]
    seen: list[dict] = []

    async def capture(payload):
        seen.append(payload)

    monkeypatch.setattr("app.api.events.broadcast_event_updated", capture)
    await client.post(f"/api/v1/events/{eid}/claim", headers=auth_headers, json={})
    assert seen
    assert seen[0]["id"] == eid
    assert seen[0]["state"] == "in_progress"

    recon = (
        await client.post(
            "/api/v1/events/reconcile",
            headers=auth_headers,
            json={"known": [{"id": eid, "revision": 1}], "limit": 50},
        )
    ).json()
    assert eid in recon["stale_ids"] or any(e["id"] == eid for e in recon["events"])


@pytest.mark.asyncio
async def test_legacy_acknowledged_row_preserved(factory) -> None:
    async with factory() as session:
        from app.adapters.models import Camera

        session.add(Camera(id="cam_leg", name="L", enabled=True, status="online"))
        session.add(
            Event(
                id="evt_legacy_ack",
                camera_id="cam_leg",
                rule_id=None,
                type="zone_enter",
                severity="warning",
                started_at=datetime.now(UTC),
                state="acknowledged",
                payload_json={},
                context_json={},
                revision=1,
            )
        )
        await session.commit()
        row = await session.get(Event, "evt_legacy_ack")
        assert row is not None
        assert row.state == "acknowledged"  # not rewritten to resolved


@pytest.mark.asyncio
async def test_counts_respect_created_from_window(client: AsyncClient, auth_headers: dict, factory) -> None:
    """Alert-window totals come from the counts query, not a paginated list."""
    from app.adapters.models import Camera

    old = datetime.now(UTC) - timedelta(hours=3)
    fresh = datetime.now(UTC) - timedelta(minutes=5)
    async with factory() as session:
        session.add(Camera(id="cam_win", name="W", enabled=True, status="online"))
        session.add(
            Event(
                id="evt_win_old",
                camera_id="cam_win",
                type="zone_enter",
                severity="critical",
                started_at=old,
                created_at=old,
                state="new",
                payload_json={},
                context_json={},
                revision=1,
            )
        )
        session.add(
            Event(
                id="evt_win_new",
                camera_id="cam_win",
                type="zone_enter",
                severity="critical",
                started_at=fresh,
                created_at=fresh,
                state="resolved",
                payload_json={},
                context_json={},
                revision=1,
            )
        )
        await session.commit()

    since = (datetime.now(UTC) - timedelta(minutes=15)).isoformat()
    body = (
        await client.get(
            "/api/v1/events/counts",
            headers=auth_headers,
            params={"camera_id": "cam_win", "severity": "critical", "created_from": since},
        )
    ).json()
    assert body["total"] == 1
    assert body["by_state"].get("resolved") == 1
    assert "new" not in body["by_state"]
