"""Phase 3.3.5C — families validation, severity, geometry delete protection, draft rule test."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from app.adapters.db import get_session_factory
from app.adapters.models import Event, Rule
from app.api.schemas import RuleConditions
from app.domain.rules.engine import (
    DetectionContext,
    RuleSnapshot,
    evaluate_rule,
    infer_trigger,
)
from app.domain.rules.rule_test import DRAFT_RULE_ID, RuleTestSession
from app.domain.rules.schedule import is_within_schedule
from app.domain.spatial import SpatialEvent
from app.domain.vision_taxonomy import class_matches_filter, expand_object_filter

ZONE = [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]]
LINE = [[0.1, 0.5], [0.9, 0.5]]
ACTIONS = [{"type": "push_notification"}]


def _dt(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 10, 5, hour, minute, tzinfo=UTC)


# --------------------------------------------------------------------------- taxonomy
def test_car_only_does_not_match_truck() -> None:
    assert class_matches_filter("car", object_classes=["car"]) is True
    assert class_matches_filter("truck", object_classes=["car"]) is False


def test_family_vehicle_matches_car() -> None:
    assert class_matches_filter("car", object_families=["VEHICLE"]) is True
    assert class_matches_filter("truck", object_families=["VEHICLE"]) is True
    assert class_matches_filter("person", object_families=["VEHICLE"]) is False


def test_detailed_classes_win_over_families_when_both_set() -> None:
    # Exact detailed-class filtering: families never widen an explicit class list.
    kw = {"object_classes": ["car"], "object_families": ["VEHICLE"]}
    assert expand_object_filter(**kw) == frozenset({"car"})
    assert class_matches_filter("car", **kw) is True
    assert class_matches_filter("truck", **kw) is False


def test_family_token_inside_classes_is_explicit_expansion() -> None:
    assert class_matches_filter("bus", object_classes=["VEHICLE"]) is True


def test_vision_package_taxonomy_mirror() -> None:
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "vision" / "object_taxonomy.py"
    if not path.exists():
        pytest.skip("services/vision not available")
    spec = importlib.util.spec_from_file_location("vision_object_taxonomy", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    cases = [
        ([], []),
        (["car"], []),
        ([], ["VEHICLE"]),
        (["car"], ["VEHICLE"]),
        (["person"], ["VEHICLE"]),
        (["VEHICLE"], []),
        ([" "], ["PERSON"]),
    ]
    for classes, fams in cases:
        assert mod.expand_object_filter(
            object_classes=classes, object_families=fams
        ) == expand_object_filter(object_classes=classes, object_families=fams)


# --------------------------------------------------------------------------- schemas / validation
def test_rule_conditions_families_only_schema() -> None:
    c = RuleConditions(object_families=["VEHICLE"], severity="critical", scenario_id="s1")
    assert c.object_classes == []
    assert c.severity == "critical"
    assert c.scenario_options is None
    with pytest.raises(ValueError):
        RuleConditions(object_classes=[], object_families=[])
    with pytest.raises(ValueError):
        RuleConditions(object_families=["VEHICLE"], severity="fatal")  # type: ignore[arg-type]


async def _camera_zone_line(client: AsyncClient, headers: dict, cam: str = "cam_c") -> None:
    r = await client.post(
        "/api/v1/cameras", headers=headers, json={"id": cam, "name": "שער", "enabled": True}
    )
    assert r.status_code == 201, r.text
    r = await client.post(
        f"/api/v1/cameras/{cam}/zones",
        headers=headers,
        json={"id": "z_c", "name": "חצר", "points": ZONE, "enabled": True},
    )
    assert r.status_code == 201, r.text
    r = await client.post(
        f"/api/v1/cameras/{cam}/lines",
        headers=headers,
        json={"id": "l_c", "name": "גדר", "points": LINE, "direction": "any", "enabled": True},
    )
    assert r.status_code == 201, r.text


@pytest.mark.asyncio
async def test_families_only_validation_ok(client: AsyncClient, auth_headers: dict) -> None:
    await _camera_zone_line(client, auth_headers)
    body = {
        "name": "רכבים בחצר",
        "conditions": {
            "object_families": ["VEHICLE"],
            "camera_id": "cam_c",
            "zone_id": "z_c",
            "trigger": "zone_enter",
            "severity": "critical",
            "scenario_id": "perimeter",
            "scenario_options": {"sensitivity": "high"},
        },
        "actions": ACTIONS,
    }
    r = await client.post("/api/v1/rules/validate", headers=auth_headers, json=body)
    assert r.status_code == 200, r.text
    assert r.json() == {"valid": True, "errors": []}

    created = await client.post("/api/v1/rules", headers=auth_headers, json=body)
    assert created.status_code == 201, created.text
    cond = created.json()["conditions"]
    assert cond["object_families"] == ["VEHICLE"]
    assert cond["severity"] == "critical"
    assert cond["scenario_id"] == "perimeter"


@pytest.mark.asyncio
async def test_missing_classes_and_families_rejected(
    client: AsyncClient, auth_headers: dict
) -> None:
    await _camera_zone_line(client, auth_headers)
    r = await client.post(
        "/api/v1/rules/validate",
        headers=auth_headers,
        json={
            "name": "x",
            "conditions": {"object_classes": ["person"], "camera_id": "cam_c", "trigger": "zone_enter"},
            "actions": ACTIONS,
        },
    )
    assert r.status_code == 200
    # zone required -> invalid, but NOT because of object filter
    errs = r.json()["errors"]
    assert errs and all("מחלקת אובייקט" not in e for e in errs)


# --------------------------------------------------------------------------- schedule
def test_overnight_schedule_reuse_helper() -> None:
    sched = {"from": "22:00", "to": "06:00"}
    assert is_within_schedule(_dt(23), sched, timezone="UTC") is True
    assert is_within_schedule(_dt(3), sched, timezone="UTC") is True
    assert is_within_schedule(_dt(15), sched, timezone="UTC") is False


# --------------------------------------------------------------------------- engine
def _line_rule(conditions: dict) -> RuleSnapshot:
    base = {"camera_id": "cam_c", "line_id": "l_c", "trigger": "line_cross"}
    base.update(conditions)
    return RuleSnapshot(
        id="r1",
        name="r",
        enabled=True,
        conditions=base,
        actions=ACTIONS,
        cooldown_seconds=0,
    )


def _line_ctx(object_class: str) -> DetectionContext:
    ev = SpatialEvent(
        kind="line_cross",
        camera_id="cam_c",
        track_id=1,
        object_class=object_class,
        confidence=0.9,
        timestamp=_dt(12),
        line_id="l_c",
        direction="a_to_b",
        occurrence_id="occ1",
    )
    return DetectionContext(
        camera_id="cam_c",
        object_class=object_class,
        track_id=1,
        confidence=0.9,
        timestamp=_dt(12),
        active_zone_ids=frozenset(),
        zone_durations={},
        camera_enabled=True,
        enabled_zone_ids=frozenset(),
        spatial_events=(ev,),
        stabilized_class=object_class,
    )


def test_engine_car_only_rule_ignores_truck_family_rule_matches_car() -> None:
    assert evaluate_rule(_line_rule({"object_classes": ["car"]}), _line_ctx("truck")) is None
    assert evaluate_rule(_line_rule({"object_classes": ["car"]}), _line_ctx("car")) is not None
    fam = _line_rule({"object_families": ["VEHICLE"]})
    assert evaluate_rule(fam, _line_ctx("car")) is not None
    assert evaluate_rule(fam, _line_ctx("truck")) is not None
    assert evaluate_rule(fam, _line_ctx("person")) is None


def test_severity_default_and_explicit() -> None:
    cls = {"object_classes": ["car"]}
    assert evaluate_rule(_line_rule(cls), _line_ctx("car")).severity == "warning"
    for sev in ("info", "warning", "critical"):
        m = evaluate_rule(_line_rule({**cls, "severity": sev}), _line_ctx("car"))
        assert m is not None and m.severity == sev
    # Unknown value falls back to the default rather than leaking into Events.
    m = evaluate_rule(_line_rule({**cls, "severity": "bogus"}), _line_ctx("car"))
    assert m is not None and m.severity == "warning"


def test_scenario_id_does_not_change_trigger_or_matching() -> None:
    plain = {"object_classes": ["car"], "line_id": "l_c"}
    tagged = {
        **plain,
        "scenario_id": "zone_enter_everything",
        "scenario_options": {"trigger": "zone_enter", "dwell": 99},
    }
    assert infer_trigger(plain) == infer_trigger(tagged) == "line_cross"
    assert infer_trigger({**tagged, "trigger": "dwell"}) == "dwell"
    a = evaluate_rule(_line_rule(plain), _line_ctx("car"))
    b = evaluate_rule(_line_rule(tagged), _line_ctx("car"))
    assert a is not None and b is not None
    assert (a.event_type, a.message_he, a.dedupe_key) == (b.event_type, b.message_he, b.dedupe_key)


# --------------------------------------------------------------------------- geometry delete
@pytest.mark.asyncio
async def test_geometry_delete_409_when_referenced(
    client: AsyncClient, auth_headers: dict
) -> None:
    await _camera_zone_line(client, auth_headers)
    rule = await client.post(
        "/api/v1/rules",
        headers=auth_headers,
        json={
            "id": "rule_zone",
            "name": "כניסה לחצר",
            "conditions": {
                "object_classes": ["person"],
                "camera_id": "cam_c",
                "zone_id": "z_c",
                "trigger": "zone_enter",
            },
            "actions": ACTIONS,
        },
    )
    assert rule.status_code == 201, rule.text
    metric = await client.post(
        "/api/v1/cameras/cam_c/metrics",
        headers=auth_headers,
        json={
            "metric_type": "entries",
            "object_type": "person",
            "scope_type": "line",
            "line_id": "l_c",
            "direction": "a_to_b",
        },
    )
    assert metric.status_code in (200, 201), metric.text

    z = await client.delete("/api/v1/zones/z_c", headers=auth_headers)
    assert z.status_code == 409, z.text
    err = z.json()["error"]
    assert err["code"] == "geometry_in_use"
    assert err["details"]["rules_count"] == 1
    assert err["details"]["metrics_count"] == 0
    assert "1" in err["message"]

    ln = await client.delete("/api/v1/lines/l_c", headers=auth_headers)
    assert ln.status_code == 409, ln.text
    assert ln.json()["error"]["details"]["metrics_count"] == 1
    assert ln.json()["error"]["details"]["rules_count"] == 0

    # Release the rule: zone becomes deletable, line is still protected by the metric.
    assert (await client.delete("/api/v1/rules/rule_zone", headers=auth_headers)).status_code == 204
    assert (await client.delete("/api/v1/zones/z_c", headers=auth_headers)).status_code == 204
    assert (await client.delete("/api/v1/lines/l_c", headers=auth_headers)).status_code == 409


@pytest.mark.asyncio
async def test_geometry_health_report_is_read_only(
    client: AsyncClient, auth_headers: dict
) -> None:
    await _camera_zone_line(client, auth_headers)
    r = await client.get("/api/v1/cameras/cam_c/geometry-health", headers=auth_headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert {(o["kind"], o["id"]) for o in body["orphans"]} == {("zone", "z_c"), ("line", "l_c")}
    assert body["dangling_rule_refs"] == []

    factory = get_session_factory()
    async with factory() as session:
        session.add(
            Rule(
                id="rule_dangling",
                name="חוק יתום",
                enabled=True,
                conditions_json={
                    "object_classes": ["person"],
                    "camera_id": "cam_c",
                    "zone_id": "z_gone",
                    "trigger": "zone_enter",
                },
                actions_json=ACTIONS,
                cooldown_seconds=0,
            )
        )
        await session.commit()
    body = (
        await client.get("/api/v1/cameras/cam_c/geometry-health", headers=auth_headers)
    ).json()
    assert [d["missing_id"] for d in body["dangling_rule_refs"]] == ["z_gone"]
    assert body["dangling_rule_refs"][0]["rule_id"] == "rule_dangling"
    # Nothing was modified.
    assert (await client.get("/api/v1/zones/z_c", headers=auth_headers)).status_code == 200
    assert (
        await client.get("/api/v1/cameras/nope/geometry-health", headers=auth_headers)
    ).status_code == 404


# --------------------------------------------------------------------------- draft rule test
def _det(track: int, cls: str, cx: float, cy: float, ts: float) -> dict:
    w, h = 1920, 1080
    x, y = cx * w, cy * h
    return {
        "type": "detection",
        "schema_version": "1.0",
        "camera_id": "cam_c",
        "class": cls,
        "confidence": 0.9,
        "bbox": [x - 60, y - 100, x + 60, y],
        "track_id": track,
        "timestamp": ts,
        "frame_size": [w, h],
        "source": "mock",
    }


async def _count_events() -> int:
    async with get_session_factory()() as session:
        return int((await session.execute(select(func.count()).select_from(Event))).scalar_one())


@pytest.mark.asyncio
async def test_draft_test_creates_no_events_and_is_isolated(
    client: AsyncClient, auth_headers: dict
) -> None:
    await _camera_zone_line(client, auth_headers)
    # Stored production rule that WOULD match the same detections.
    r = await client.post(
        "/api/v1/rules",
        headers=auth_headers,
        json={
            "id": "rule_prod",
            "name": "ייצור",
            "conditions": {
                "object_families": ["VEHICLE"],
                "camera_id": "cam_c",
                "zone_id": "z_c",
                "trigger": "zone_enter",
            },
            "actions": ACTIONS,
        },
    )
    assert r.status_code == 201, r.text

    session = RuleTestSession(
        camera_id="cam_c",
        session_factory=get_session_factory(),
        conditions={
            "object_families": ["VEHICLE"],
            "zone_id": "z_c",
            "trigger": "zone_enter",
            "severity": "critical",
        },
        max_duration_seconds=30,
    )
    assert session.rule.id == DRAFT_RULE_ID
    base = 1_790_000_000.0
    batch = [
        _det(5, "truck", 0.05, 0.5, base),
        _det(5, "truck", 0.5, 0.5, base + 1),
        _det(5, "truck", 0.5, 0.5, base + 2),
        _det(6, "person", 0.5, 0.5, base + 2),
    ]
    before = await _count_events()
    matches = await session.evaluate_batch(batch)
    assert await _count_events() == before == 0

    assert len(matches) == 1  # the person track is not a VEHICLE
    m = matches[0]
    assert m["status"] == "confirmed"
    assert m["object_class"] == "truck"
    assert m["track_id"] == 5
    assert m["spatial_event"] == "zone_enter"
    assert m["message_he"]
    assert m["evidence"]["severity"] == "critical"
    assert m["evidence"]["zone_id"] == "z_c"

    # Production rule row is untouched; test never feeds production state.
    async with get_session_factory()() as s:
        row = await s.get(Rule, "rule_prod")
        assert row is not None and row.last_triggered_at is None
    assert session.pipeline.tracker is not None

    session.stop()
    assert session.status()["active"] is False
    assert len(session.status()["matches"]) == 1
    assert await session.evaluate_batch(batch) == []


@pytest.mark.asyncio
async def test_draft_test_auto_stops_after_max_duration(
    client: AsyncClient, auth_headers: dict
) -> None:
    await _camera_zone_line(client, auth_headers)
    session = RuleTestSession(
        camera_id="cam_c",
        session_factory=get_session_factory(),
        conditions={"object_classes": ["person"], "zone_id": "z_c", "trigger": "zone_enter"},
        max_duration_seconds=0.01,
    )
    import asyncio

    await asyncio.sleep(0.05)
    assert session.active is False
    assert await session.evaluate_batch([_det(1, "person", 0.5, 0.5, 1_790_000_000.0)]) == []


@pytest.mark.asyncio
async def test_rule_test_api_lifecycle(client: AsyncClient, auth_headers: dict) -> None:
    await _camera_zone_line(client, auth_headers)
    app = client._transport.app  # type: ignore[attr-defined]
    if getattr(app.state, "live_manager", None) is None:
        from app.domain.live.manager import LiveCameraManager
        import asyncio

        app.state.live_manager = LiveCameraManager(
            get_session_factory(), app.state.detection_pipeline, asyncio.get_running_loop()
        )
    manager = app.state.live_manager

    cond = {"object_families": ["VEHICLE"], "zone_id": "z_c", "trigger": "zone_enter"}
    bad = await client.post(
        "/api/v1/cameras/cam_c/rule-test/start",
        headers=auth_headers,
        json={"conditions": {**cond, "zone_id": "missing"}},
    )
    assert bad.status_code == 422
    assert (
        await client.post(
            "/api/v1/cameras/nope/rule-test/start", headers=auth_headers, json={"conditions": cond}
        )
    ).status_code == 404

    start = await client.post(
        "/api/v1/cameras/cam_c/rule-test/start",
        headers=auth_headers,
        json={"conditions": cond, "cooldown_seconds": 0, "max_duration_seconds": 60},
    )
    assert start.status_code == 200, start.text
    assert start.json()["session_id"].startswith("rtest_")

    status = await client.get("/api/v1/cameras/cam_c/rule-test/status", headers=auth_headers)
    assert status.json()["active"] is True and status.json()["match_count"] == 0

    base = 1_790_000_000.0
    await manager._feed_rule_test(
        "cam_c",
        [_det(9, "car", 0.05, 0.5, base), _det(9, "car", 0.5, 0.5, base + 1)],
    )
    status = (
        await client.get("/api/v1/cameras/cam_c/rule-test/status", headers=auth_headers)
    ).json()
    assert status["match_count"] == 1
    assert status["matches"][0]["object_class"] == "car"
    assert await _count_events() == 0

    stop = await client.post("/api/v1/cameras/cam_c/rule-test/stop", headers=auth_headers)
    assert stop.status_code == 200
    assert stop.json()["active"] is False and stop.json()["match_count"] == 1
    after = (
        await client.get("/api/v1/cameras/cam_c/rule-test/status", headers=auth_headers)
    ).json()
    assert after["active"] is False and after["matches"] == []
