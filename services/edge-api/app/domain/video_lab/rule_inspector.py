"""Development Rule Inspector — runtime diagnostics for Video Lab / AI Test.

Produces bounded per-decision traces from actual spatial + rule evaluation
(not simulated). Kept behind video_lab / debug feature paths.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from app.domain.rules.engine import (
    DetectionContext,
    RuleSnapshot,
    evaluate_rule,
    infer_trigger,
)
from app.domain.rules.schedule import is_within_schedule
from app.domain.rules.tracker import ZonePresenceTracker
from app.domain.spatial.line_tracker import LineCrossingTracker
from app.domain.spatial.lines import detection_point_normalized
from app.domain.zones.geometry import detection_in_zone

# Bound memory: keep the most recent decisions only.
_MAX_DECISIONS = 500


def _to_dt(ts: float) -> datetime:
    return datetime.fromtimestamp(float(ts), tz=UTC)


def _fmt_video_clock(sec: float | None) -> str:
    if sec is None:
        return "—"
    s = max(0.0, float(sec))
    m = int(s // 60)
    r = s - m * 60
    return f"{m:02d}:{r:06.3f}"


def build_rule_inspector(
    *,
    camera_id: str,
    rules: list[Any],
    zones: list[Any],
    lines: list[Any],
    detections: list[dict[str, Any]],
    base_unix_ts: float,
    triggered_rule_ids: set[str],
    event_rows: list[Any] | None = None,
    max_decisions: int = _MAX_DECISIONS,
) -> dict[str, Any]:
    """Replay detections through spatial + rule gates and record decisions.

    Uses the same bottom-center zone test and video timestamps as the product
    pipeline. Output is intended for the Video Lab Rule Inspector UI.
    """
    enabled_zone_ids = frozenset(
        z.id for z in zones if z.enabled and getattr(z, "kind", "polygon") == "polygon"
    )
    zone_names = {z.id: z.name for z in zones}
    line_names = {ln.id: ln.name for ln in lines}

    relevant_rules = []
    for rule in rules:
        cond = dict(rule.conditions_json or {})
        rc = cond.get("camera_id")
        if rc and rc != camera_id:
            continue
        relevant_rules.append(rule)

    tracker = ZonePresenceTracker()
    line_tracker = LineCrossingTracker(min_cross_interval_sec=0.05)
    dwell_by_zone: dict[str, float] = {}
    for rule in relevant_rules:
        cond = dict(rule.conditions_json or {})
        if infer_trigger(cond) == "dwell":
            zid = cond.get("zone_id")
            if zid:
                dwell_by_zone[zid] = float(cond.get("min_duration_seconds") or 0)

    decisions: list[dict[str, Any]] = []
    ordered = sorted(
        [d for d in detections if d.get("type") == "detection" and d.get("track_id") is not None],
        key=lambda d: (float(d.get("timestamp") or 0.0), int(d.get("track_id") or 0)),
    )

    last_at: datetime | None = None
    for det in ordered:
        object_class = str(det["class"])
        track_id = int(det["track_id"])
        bbox = det.get("bbox") or []
        frame_size = det.get("frame_size") or [1920, 1080]
        confidence = float(det.get("confidence") or 0)
        at = _to_dt(float(det["timestamp"]))
        last_at = at
        video_sec = float(det["timestamp"]) - float(base_unix_ts)
        if det.get("video_timestamp_sec") is not None:
            video_sec = float(det["video_timestamp_sec"])

        spatial_kinds: list[str] = []
        active_zone_ids: set[str] = set()
        zone_durations: dict[str, float] = {}
        prev_inside: dict[str, bool] = {}

        from app.domain.spatial import SpatialEvent

        spatial: list[SpatialEvent] = []
        try:
            point = detection_point_normalized(bbox, frame_size)
        except ValueError:
            point = None
        for zone in zones:
            if not zone.enabled or getattr(zone, "kind", "polygon") != "polygon":
                continue
            key = (camera_id, track_id, zone.id)
            was = key in tracker._states  # noqa: SLF001 — inspector needs prior state
            prev_inside[zone.id] = was
            inside = detection_in_zone(bbox, frame_size, zone.points_json)
            transitions = tracker.update(
                camera_id=camera_id,
                track_id=track_id,
                zone_id=zone.id,
                object_class=object_class,
                inside=inside,
                at=at,
                dwell_threshold_sec=dwell_by_zone.get(zone.id),
                point=point,
                bbox=bbox,
            )
            for tr in transitions:
                spatial_kinds.append(tr.kind)
                if tr.kind == "zone_presence":
                    active_zone_ids.add(zone.id)
                    zone_durations[zone.id] = tr.duration_seconds
                spatial.append(
                    SpatialEvent(
                        kind=tr.kind,  # type: ignore[arg-type]
                        camera_id=camera_id,
                        track_id=track_id,
                        object_class=object_class,
                        confidence=confidence,
                        timestamp=at,
                        zone_id=tr.zone_id,
                        duration_seconds=tr.duration_seconds,
                        occurrence_id=tr.occurrence_id,
                        point=point,
                    )
                )

        if point is not None:
            for ln in lines:
                if not ln.enabled:
                    continue
                cross = line_tracker.update(
                    camera_id=camera_id,
                    track_id=track_id,
                    line_id=ln.id,
                    points=list(ln.points_json or []),
                    point=point,
                    at=at,
                )
                if cross is not None:
                    spatial_kinds.append(f"line_cross:{cross.direction}")
                    spatial.append(
                        SpatialEvent(
                            kind="line_cross",
                            camera_id=camera_id,
                            track_id=track_id,
                            object_class=object_class,
                            confidence=confidence,
                            timestamp=at,
                            line_id=cross.line_id,
                            direction=cross.direction,
                            point=cross.point,
                            occurrence_id=cross.occurrence_id,
                        )
                    )

        # Only emit inspector rows when something spatial changed or a rule matches.
        interesting = bool(spatial_kinds) or bool(
            set(spatial_kinds) & {"zone_enter", "zone_exit", "dwell_threshold_reached", "line_cross"}
        )
        # Also sample presence every ~2s of video time for dwell visibility
        sample_presence = bool(active_zone_ids) and (int(video_sec * 2) % 4 == 0)

        for rule in relevant_rules:
            cond = dict(rule.conditions_json or {})
            trigger = infer_trigger(cond)
            snap = RuleSnapshot(
                id=rule.id,
                name=rule.name,
                enabled=bool(rule.enabled),
                conditions=cond,
                actions=list(rule.actions_json or []),
                cooldown_seconds=int(rule.cooldown_seconds or 0),
                last_triggered_at=getattr(rule, "last_triggered_at", None),
            )
            ctx = DetectionContext(
                camera_id=camera_id,
                object_class=object_class,
                track_id=track_id,
                confidence=confidence,
                timestamp=at,
                active_zone_ids=frozenset(active_zone_ids),
                zone_durations=dict(zone_durations),
                camera_enabled=True,
                enabled_zone_ids=enabled_zone_ids,
                zone_names=zone_names,
                line_names=line_names,
                spatial_events=tuple(spatial),
            )

            zone_id = cond.get("zone_id")
            inside_now = zone_id in active_zone_ids if zone_id else None
            prev_state = "inside" if (zone_id and prev_inside.get(zone_id)) else "outside"
            curr_state = "inside" if inside_now else "outside"

            class_ok = not cond.get("object_classes") or object_class in (cond.get("object_classes") or [])
            from app.domain.rules.engine import _schedule_timezone

            schedule_ok = is_within_schedule(
                at, cond.get("schedule"), timezone=_schedule_timezone()
            )
            cooldown_ok = True
            if snap.cooldown_seconds > 0 and snap.last_triggered_at is not None:
                last = snap.last_triggered_at
                if last.tzinfo is None:
                    last = last.replace(tzinfo=UTC)
                cooldown_ok = (at - last).total_seconds() >= snap.cooldown_seconds

            match = evaluate_rule(snap, ctx) if rule.enabled else None
            result = "EVENT_TRIGGERED" if match is not None else "SUPPRESSED"
            reject_reason = None
            if match is None:
                if not rule.enabled:
                    reject_reason = "rule_disabled"
                    result = "REJECTED"
                elif not class_ok:
                    reject_reason = "class_filter"
                    result = "REJECTED"
                elif not schedule_ok:
                    reject_reason = "schedule"
                    result = "REJECTED"
                elif trigger in {"zone_enter", "zone_exit", "dwell", "line_cross"} and not any(
                    (s.kind == trigger or (trigger == "dwell" and s.kind == "dwell_threshold_reached")
                     or (trigger == "line_cross" and s.kind == "line_cross"))
                    for s in spatial
                ):
                    reject_reason = "no_spatial_transition"
                    result = "REJECTED"
                elif not cooldown_ok and trigger not in {"zone_enter", "zone_exit", "line_cross"}:
                    reject_reason = "cooldown"
                    result = "REJECTED"
                else:
                    reject_reason = "conditions_not_met"
                    result = "REJECTED"

            if not interesting and not sample_presence and match is None:
                continue

            decisions.append(
                {
                    "video_time_sec": round(video_sec, 3),
                    "video_time": _fmt_video_clock(video_sec),
                    "rule_id": rule.id,
                    "rule_name": rule.name,
                    "trigger": trigger,
                    "object_class": object_class,
                    "track_id": track_id,
                    "confidence": round(confidence, 3),
                    "position_ref": "bbox_bottom_center",
                    "inside_zone": inside_now,
                    "zone_id": zone_id,
                    "previous_spatial_state": prev_state if zone_id else None,
                    "current_spatial_state": curr_state if zone_id else None,
                    "dwell_seconds": round(zone_durations.get(zone_id, 0.0), 3) if zone_id else None,
                    "spatial_events": list(spatial_kinds),
                    "class_filter": "passed" if class_ok else "failed",
                    "schedule": "passed" if schedule_ok else "failed",
                    "cooldown": "passed" if cooldown_ok else "failed",
                    "result": result,
                    "reject_reason": reject_reason,
                    "event_type": match.event_type if match else None,
                    "message_he": match.message_he if match else None,
                }
            )
            if len(decisions) >= max_decisions:
                break
        if len(decisions) >= max_decisions:
            break

    # Finalize open zones (same as pipeline)
    if last_at is not None and len(decisions) < max_decisions:
        from app.domain.spatial import SpatialEvent

        for tid, cls, tr in tracker.flush_camera(camera_id, now=last_at):
            exit_at = tr.entered_at + timedelta(seconds=tr.duration_seconds)
            video_sec = exit_at.timestamp() - float(base_unix_ts)
            spat = SpatialEvent(
                kind="zone_exit",
                camera_id=camera_id,
                track_id=int(tid),
                object_class=cls,
                confidence=0.0,
                timestamp=exit_at,
                zone_id=tr.zone_id,
                duration_seconds=tr.duration_seconds,
                occurrence_id=tr.occurrence_id,
            )
            for rule in relevant_rules:
                cond = dict(rule.conditions_json or {})
                if infer_trigger(cond) != "zone_exit":
                    continue
                if cond.get("zone_id") != tr.zone_id:
                    continue
                snap = RuleSnapshot(
                    id=rule.id,
                    name=rule.name,
                    enabled=bool(rule.enabled),
                    conditions=cond,
                    actions=list(rule.actions_json or []),
                    cooldown_seconds=int(rule.cooldown_seconds or 0),
                )
                ctx = DetectionContext(
                    camera_id=camera_id,
                    object_class=cls,
                    track_id=int(tid),
                    confidence=0.0,
                    timestamp=exit_at,
                    active_zone_ids=frozenset(),
                    zone_durations={},
                    camera_enabled=True,
                    enabled_zone_ids=enabled_zone_ids,
                    zone_names=zone_names,
                    line_names=line_names,
                    spatial_events=(spat,),
                )
                match = evaluate_rule(snap, ctx) if rule.enabled else None
                decisions.append(
                    {
                        "video_time_sec": round(video_sec, 3),
                        "video_time": _fmt_video_clock(video_sec),
                        "rule_id": rule.id,
                        "rule_name": rule.name,
                        "trigger": "zone_exit",
                        "object_class": cls,
                        "track_id": int(tid),
                        "confidence": 0.0,
                        "position_ref": "bbox_bottom_center",
                        "inside_zone": False,
                        "zone_id": tr.zone_id,
                        "previous_spatial_state": "inside",
                        "current_spatial_state": "outside",
                        "dwell_seconds": round(float(tr.duration_seconds), 3),
                        "spatial_events": ["zone_exit", "finalized_at_video_end"],
                        "class_filter": "passed",
                        "schedule": "passed",
                        "cooldown": "passed",
                        "result": "EVENT_TRIGGERED" if match else "REJECTED",
                        "reject_reason": None if match else "conditions_not_met",
                        "event_type": match.event_type if match else None,
                        "message_he": match.message_he if match else None,
                    }
                )
                if len(decisions) >= max_decisions:
                    break

    event_summaries = []
    for row in event_rows or []:
        payload = dict(getattr(row, "payload_json", None) or {})
        started = getattr(row, "started_at", None)
        vts = payload.get("video_timestamp_sec")
        if vts is None and started is not None:
            st = started if started.tzinfo else started.replace(tzinfo=UTC)
            vts = st.timestamp() - float(base_unix_ts)
        event_summaries.append(
            {
                "event_id": row.id,
                "rule_id": row.rule_id,
                "type": row.type,
                "track_id": row.track_id,
                "object_class": row.object_class,
                "video_time_sec": round(float(vts), 3) if vts is not None else None,
                "video_time": _fmt_video_clock(float(vts) if vts is not None else None),
                "message_he": row.message_he,
                "finalized": bool(payload.get("finalized")),
            }
        )

    return {
        "position_semantics": (
            "אובייקט נחשב בתוך אזור כאשר נקודת מרכז-תחתית של תיבת התוחמת "
            "(bbox bottom-center) בנורמליזציה 0–1 נמצאת בתוך פוליגון האזור."
        ),
        "timestamp_semantics": (
            "תזמון התנהגותי מונע מ־base_unix_ts + video_timestamp_sec "
            "(זמן מקור הווידאו), לא ממהירות עיבוד."
        ),
        "decisions": decisions[-max_decisions:],
        "decisions_truncated": len(decisions) >= max_decisions,
        "events": event_summaries,
        "triggered_rule_ids": sorted(triggered_rule_ids),
        "zone_names": zone_names,
        "line_names": line_names,
    }
