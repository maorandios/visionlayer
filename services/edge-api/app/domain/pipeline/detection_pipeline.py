"""Detection pipeline: detections → spatial events → rules → product Events."""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.models import Camera, Event, Line, Rule, Zone
from app.domain.counters import CounterStore
from app.domain.metrics import MetricsContext, MetricsEngine, TrackObservation
from app.domain.rules.engine import (
    DetectionContext,
    RuleMatch,
    RuleSnapshot,
    aggregation_from_conditions,
    counter_key_for_rule,
    evaluate_rules,
    infer_trigger,
    uses_per_track_cooldown,
)
from app.domain.rules.tracker import ZonePresenceTracker
from app.domain.spatial import SpatialEvent
from app.domain.spatial.crossing_verification import CrossingVerifier
from app.domain.spatial.ground_contact import GroundContactEstimator, StrategyName
from app.domain.spatial.line_tracker import LineCrossingTracker
from app.domain.spatial.lines import edge_slack_from_bbox
from app.domain.spatial.reference_point import ReferencePoint, build_reference
from app.domain.spatial.rider_association import confirmed_rider_person_ids
from app.domain.spatial.track_recovery import TrackRecoveryEngine
from app.domain.spatial.trajectory import TrajectoryStore
from app.domain.spatial.trajectory_reliability import TrajectoryReliabilityStore
from app.domain.events.context import build_historical_context
from app.domain.events.lifecycle import record_system_created
from app.domain.vision_taxonomy import class_matches_filter, family_of
from app.domain.zones.geometry import detection_in_zone, point_in_polygon

SPATIAL_PROFILES = frozenset(
    {
        "production",
        "ground_contact",
        "trajectory",
        "recovery",
        "crossing",
        "rider",
        "combined",
    }
)

logger = logging.getLogger(__name__)

TOPIC_DETECTIONS = "detections"
_TWO_WHEEL_CLASSES = frozenset({"motorcycle", "bicycle"})
_RIDER_IOU = 0.12


def _bbox_iou(a: list[float] | tuple[float, ...], b: list[float] | tuple[float, ...]) -> float:
    ax1, ay1, ax2, ay2 = (float(x) for x in a[:4])
    bx1, by1, bx2, by2 = (float(x) for x in b[:4])
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    aa = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    bb = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    return float(inter / (aa + bb - inter + 1e-9))


def _person_sits_on_two_wheeler(
    person_bbox: list[float] | tuple[float, ...],
    bike_bbox: list[float] | tuple[float, ...],
) -> bool:
    """True when a person box is the rider of an overlapping motorcycle or bicycle."""
    if _bbox_iou(person_bbox, bike_bbox) >= _RIDER_IOU:
        return True
    px1, py1, px2, py2 = (float(x) for x in person_bbox[:4])
    bx1, by1, bx2, by2 = (float(x) for x in bike_bbox[:4])
    pcx = (px1 + px2) / 2.0
    # Rider torso sits above the bike; feet/contact stay near the bike bottom.
    horiz = bx1 - 0.15 * max(1.0, bx2 - bx1) <= pcx <= bx2 + 0.15 * max(1.0, bx2 - bx1)
    vertical = py1 <= by2 and py2 >= by1
    return bool(horiz and vertical and py2 >= by1 + 0.35 * max(1.0, by2 - by1))


def rider_person_track_ids(detections: list[dict[str, Any]]) -> set[int]:
    """Person tracks that overlap a motorcycle or bicycle in the same observation batch."""
    bikes: list[list[float]] = []
    people: list[tuple[int, list[float]]] = []
    for det in detections:
        cls = str(det.get("stabilized_class") or det.get("class") or "")
        track_id = det.get("track_id")
        bbox = det.get("bbox")
        if track_id is None or not isinstance(bbox, (list, tuple)) or len(bbox) < 4:
            continue
        if cls in _TWO_WHEEL_CLASSES:
            bikes.append([float(x) for x in bbox[:4]])
        elif cls == "person":
            people.append((int(track_id), [float(x) for x in bbox[:4]]))
    riders: set[int] = set()
    if not bikes:
        return riders
    for track_id, person_bbox in people:
        if any(_person_sits_on_two_wheeler(person_bbox, bike) for bike in bikes):
            riders.add(track_id)
    return riders


def _to_datetime(timestamp: float) -> datetime:
    return datetime.fromtimestamp(float(timestamp), tz=UTC)


def _enrich_running_count(
    match: RuleMatch,
    *,
    rule: RuleSnapshot,
    ctx: DetectionContext,
    counters: CounterStore,
    track_id: int,
    at: datetime,
) -> RuleMatch:
    """Attach cumulative unique count for wizard «רק לספור» rules."""
    if not rule.conditions.get("running_count"):
        return match
    if track_id is None:
        return match
    key = counter_key_for_rule(rule, ctx)
    count = counters.tick(key=key, track_id=int(track_id), at=at, window_seconds=None)
    base = (match.message_he or "").strip()
    message = f"{base} · סה״כ {count}" if base else f"סה״כ {count}"
    return replace(
        match,
        count=count,
        event_type="count_progress",
        message_he=message,
        dedupe_key=match.dedupe_key or f"{rule.id}:count:{track_id}:{count}",
    )


def _video_ts_for_track(
    detections: list[dict[str, Any]],
    *,
    track_id: int,
    exit_at: datetime,
) -> float | None:
    """Best-effort source-video seconds for a finalized/expired track exit."""
    for det in reversed(detections):
        if int(det.get("track_id") or -1) != track_id:
            continue
        if det.get("video_timestamp_sec") is not None:
            return float(det["video_timestamp_sec"])
        break

    ref = next(
        (
            d
            for d in detections
            if d.get("video_timestamp_sec") is not None and d.get("timestamp") is not None
        ),
        None,
    )
    if ref is None:
        return None
    base = float(ref["timestamp"]) - float(ref["video_timestamp_sec"])
    return max(0.0, exit_at.timestamp() - base)


def _dry_run_record(
    match: RuleMatch,
    payload: dict[str, Any],
    *,
    at: datetime,
    object_class: str,
    track_id: int,
    confidence: float,
) -> dict[str, Any]:
    """Serializable record of a draft-test match (what the Event would have contained)."""
    detection = payload.get("detection") or {}
    evidence: dict[str, Any] = {
        "rule_id": match.rule_id,
        "event_type": match.event_type,
        "severity": match.severity,
        "confidence": confidence,
        "duration_seconds": match.duration_seconds,
        "bbox": detection.get("bbox"),
        "frame_index": detection.get("frame_index"),
    }
    for key in (
        "zone_id",
        "line_id",
        "direction",
        "count",
        "threshold",
        "window_seconds",
        "operator",
        "intersection_point",
        "prev_point",
        "spatial_diagnostic",
        "object_family",
        "stabilized_class",
        "raw_class",
        "video_timestamp_sec",
    ):
        if payload.get(key) is not None:
            evidence[key] = payload[key]
    return {
        "status": "confirmed",
        "timestamp": at,
        "object_class": object_class,
        "track_id": track_id,
        "spatial_event": match.spatial_event,
        "message_he": match.message_he,
        "evidence": evidence,
    }


class DetectionPipeline:
    """Consumes unified Detection payloads and persists matching Events."""

    def __init__(
        self,
        session_factory: Any,
        tracker: ZonePresenceTracker | None = None,
        line_tracker: LineCrossingTracker | None = None,
        counters: CounterStore | None = None,
        metrics: MetricsEngine | None = None,
        *,
        stale_track_gap_sec: float = 5.0,
        spatial_profile: str = "production",
        ground_contact_strategy: str = "combined",
    ) -> None:
        profile = str(spatial_profile or "production")
        if profile not in SPATIAL_PROFILES:
            raise ValueError(f"unknown spatial_profile: {profile}")
        self.spatial_profile = profile
        self._session_factory = session_factory
        self.tracker = tracker or ZonePresenceTracker()
        self.line_tracker = line_tracker or LineCrossingTracker()
        self.counters = counters or CounterStore()
        self.metrics = metrics or MetricsEngine()
        self.trajectories = TrajectoryStore()
        self.stale_track_gap_sec = stale_track_gap_sec
        self._use_ground_contact = profile in {"ground_contact", "combined"}
        self._use_trajectory = profile in {"trajectory", "combined"}
        self._use_recovery = profile in {"recovery", "combined"}
        self._use_crossing = profile in {"crossing", "combined"}
        self._use_rider = profile in {"rider", "combined"}
        strategy: StrategyName = (
            ground_contact_strategy  # type: ignore[assignment]
            if ground_contact_strategy in {"ema", "median", "timestamp_adaptive", "motion_consistent", "bbox_stable", "combined"}
            else "combined"
        )
        self.ground_contact = GroundContactEstimator(strategy=strategy) if self._use_ground_contact else None
        self.trajectory_reliability = TrajectoryReliabilityStore() if self._use_trajectory else None
        self.track_recovery = TrackRecoveryEngine() if self._use_recovery else None
        self.crossing_verifier = (
            CrossingVerifier(self.line_tracker) if self._use_crossing else None
        )
        # Cross-chunk once_per_track dedupe for progressive Video Lab evaluation.
        self._run_fired: dict[str, set[str]] = {}
        self._ref_prev: dict[tuple[str, int], tuple[float, float]] = {}
        self._spatial_seen: set[str] = set()
        self._last_batch_spatial: list[SpatialEvent] = []
        self.last_diagnostics: dict[str, Any] = {}
        self.last_batch_stages_ms: dict[str, float] = {}
        # Presence/dwell cooldown scoped per (rule_id, track_id) so a new object
        # can alert immediately while the previous one is still cooling down.
        self._rule_track_cooldown: dict[tuple[str, int], datetime] = {}
        # Serialize overlapping live + bus/simulate batches per camera (cooldown TOCTOU).
        self._batch_locks: dict[str, asyncio.Lock] = {}

    def _clear_spatial_camera(self, camera_id: str) -> None:
        self.tracker.clear_camera(camera_id)
        self.line_tracker.clear_camera(camera_id)
        if self.crossing_verifier is not None:
            self.crossing_verifier.clear_camera(camera_id)
        if self.ground_contact is not None:
            self.ground_contact.reset(camera_id)
        if self.trajectory_reliability is not None:
            self.trajectory_reliability.clear_camera(camera_id)
        if self.track_recovery is not None:
            self.track_recovery.clear_camera(camera_id)
        self._ref_prev = {k: v for k, v in self._ref_prev.items() if k[0] != camera_id}

    def clear_run_dedupe(self, analysis_run_id: str | None = None) -> None:
        """Clear once-per-track fire keys for a run (or all).

        A full clear (``analysis_run_id is None``) also resets ``_spatial_seen`` so a
        restarted analysis can re-emit the same occurrence ids after the tracker was
        reset — without this, identical video timestamps are silently dropped.
        """
        if analysis_run_id is None:
            self._run_fired.clear()
            self._spatial_seen.clear()
            self._rule_track_cooldown.clear()
        else:
            self._run_fired.pop(analysis_run_id, None)

    async def handle(self, _topic: str, detection: dict[str, Any]) -> list[str]:
        return await self.handle_batch([detection], once_per_track=False)

    async def handle_batch(
        self,
        detections: list[dict[str, Any]],
        *,
        once_per_track: bool = True,
        metrics_scope: str = "production",
        analysis_run_id: str | None = None,
        finalize: bool = False,
        allow_stale_expiry: bool = True,
        emit_exit_rules: bool = False,
        rules_override: list[RuleSnapshot] | None = None,
        match_sink: list[dict[str, Any]] | None = None,
    ) -> list[str]:
        """Evaluate a batch of detections for one camera.

        Dry-run (draft rule test): when ``match_sink`` is given the batch is evaluated
        against ``rules_override`` ONLY (stored rules are not loaded), matches are
        appended to the sink, and nothing is persisted: no Event rows, no
        ``Rule.last_triggered_at`` update, no metrics ingest, no commit.

        ``metrics_scope`` / ``analysis_run_id`` isolate metric writes (Video Lab passes
        ``video_lab`` + the run id). ``finalize`` closes all open zone presences at the
        end of the batch (end of a video) so dwell sessions and occupancy settle.

        When ``analysis_run_id`` is set, ``once_per_track`` dedupe persists across
        chunked ``handle_batch`` calls until ``finalize=True`` (or ``clear_run_dedupe``).

        ``allow_stale_expiry`` should be False for intermediate Video Lab chunks so a
        track that continues in the next chunk is not closed at the chunk boundary.

        ``emit_exit_rules`` controls whether synthetic exits from finalize/stale expiry
        create product ``zone_exit`` alerts. Default False: end-of-stream / stop must
        not invent physical exit events (Phase 1.6). Natural exits from ``inside=False``
        detections still evaluate rules normally.
        """
        valid = [d for d in detections if d.get("type") == "detection"]
        if not valid:
            return []
        # Spatial enter/exit depends on chronological order; callers may not sort.
        valid.sort(key=lambda d: (float(d.get("timestamp") or 0.0), int(d.get("track_id") or 0)))

        camera_id = str(valid[0]["camera_id"])
        lock = self._batch_locks.setdefault(camera_id, asyncio.Lock())
        async with lock:
            return await self._handle_batch_locked(
                valid,
                camera_id=camera_id,
                once_per_track=once_per_track,
                metrics_scope=metrics_scope,
                analysis_run_id=analysis_run_id,
                finalize=finalize,
                allow_stale_expiry=allow_stale_expiry,
                emit_exit_rules=emit_exit_rules,
                rules_override=rules_override,
                match_sink=match_sink,
            )

    async def _handle_batch_locked(
        self,
        valid: list[dict[str, Any]],
        *,
        camera_id: str,
        once_per_track: bool,
        metrics_scope: str,
        analysis_run_id: str | None,
        finalize: bool,
        allow_stale_expiry: bool,
        emit_exit_rules: bool,
        rules_override: list[RuleSnapshot] | None,
        match_sink: list[dict[str, Any]] | None,
    ) -> list[str]:
        metrics_ctx = MetricsContext(scope=metrics_scope, analysis_run_id=analysis_run_id)
        t_batch = time.perf_counter()
        async with self._session_factory() as session:
            assert isinstance(session, AsyncSession)
            camera = await session.get(Camera, camera_id)
            if camera is None:
                return []
            # Video Lab cameras stay disabled as live sources. Isolated analysis still
            # records metrics and rule matches for that run. Production live analysis
            # continues to skip a disabled camera.
            if not camera.enabled and metrics_scope != "video_lab":
                return []

            zones_result = await session.execute(select(Zone).where(Zone.camera_id == camera_id))
            zones = list(zones_result.scalars().all())
            enabled_zones = [z for z in zones if z.enabled and z.kind == "polygon"]
            enabled_zone_ids = frozenset(z.id for z in enabled_zones)
            zone_names = {z.id: z.name for z in zones}

            lines_result = await session.execute(select(Line).where(Line.camera_id == camera_id))
            lines = list(lines_result.scalars().all())
            enabled_lines = [ln for ln in lines if ln.enabled]
            line_names = {ln.id: ln.name for ln in lines}

            if rules_override is not None:
                rule_rows = []
                last_triggered: dict[str, datetime | None] = {
                    s.id: s.last_triggered_at for s in rules_override
                }
                actions_by_rule = {s.id: list(s.actions or []) for s in rules_override}
                rule_row_by_id = {}
                cond_sources = [dict(s.conditions or {}) for s in rules_override]
            else:
                rules_result = await session.execute(select(Rule))
                rule_rows = list(rules_result.scalars().all())
                last_triggered = {r.id: r.last_triggered_at for r in rule_rows}
                actions_by_rule = {r.id: list(r.actions_json or []) for r in rule_rows}
                rule_row_by_id = {r.id: r for r in rule_rows}
                cond_sources = [dict(r.conditions_json or {}) for r in rule_rows]

            t_db = time.perf_counter()

            # Dwell thresholds per zone from rules (max among dwell/presence rules)
            dwell_by_zone: dict[str, float] = {}
            for cond in cond_sources:
                trigger = infer_trigger(cond)
                zid = cond.get("zone_id")
                if not zid:
                    continue
                if trigger == "dwell":
                    dwell_by_zone[zid] = float(cond.get("min_duration_seconds") or 0)
                elif trigger == "zone_presence" and int(cond.get("min_duration_seconds") or 0) > 0:
                    # also emit dwell spatial for presence rules with duration, for diagnostics
                    pass

            def _snapshots(track_id: int | None = None) -> list[RuleSnapshot]:
                def _track_at(rule_id: str) -> datetime | None:
                    if track_id is None:
                        return None
                    return self._rule_track_cooldown.get((rule_id, track_id))

                if rules_override is not None:
                    return [
                        replace(
                            s,
                            last_triggered_at=last_triggered.get(s.id),
                            track_last_triggered_at=_track_at(s.id),
                        )
                        for s in rules_override
                    ]
                return [
                    RuleSnapshot(
                        id=r.id,
                        name=r.name,
                        enabled=r.enabled,
                        conditions=dict(r.conditions_json or {}),
                        actions=actions_by_rule[r.id],
                        cooldown_seconds=int(r.cooldown_seconds or 0),
                        last_triggered_at=last_triggered.get(r.id),
                        track_last_triggered_at=_track_at(r.id),
                    )
                    for r in rule_rows
                ]

            created_ids: list[str] = []
            if analysis_run_id and once_per_track:
                fired = self._run_fired.setdefault(analysis_run_id, set())
            else:
                fired = set()
            all_spatial: list[SpatialEvent] = []
            observations: list[TrackObservation] = []
            last_at: datetime | None = None

            frame_rejections: list[dict[str, Any]] = []
            if self.track_recovery is not None and valid:
                ts = float(valid[0].get("timestamp") or 0.0)
                valid = self.track_recovery.observe_batch(
                    camera_id=camera_id,
                    timestamp=ts,
                    detections=valid,
                )
            rider_tracks = (
                confirmed_rider_person_ids(valid)
                if self._use_rider
                else rider_person_track_ids(valid)
            )
            for detection in valid:
                if str(detection.get("camera_id")) != camera_id:
                    continue
                object_class = str(
                    detection.get("stabilized_class") or detection["class"]
                )
                raw_class = str(detection.get("raw_class") or detection["class"])
                object_family = detection.get("object_family") or family_of(object_class)
                observed = detection.get("observed")
                if observed is None:
                    observed = True
                track_id = detection.get("track_id")
                bbox = detection["bbox"]
                frame_size = detection.get("frame_size") or [1920, 1080]
                confidence = float(detection.get("confidence") or 0)
                frame_seq = detection.get("frame_index")
                at = _to_datetime(detection["timestamp"])
                if track_id is None:
                    continue
                track_id_int = int(track_id)
                last_at = at if last_at is None or at > last_at else last_at
                observations.append(
                    TrackObservation(
                        camera_id=camera_id,
                        track_id=track_id_int,
                        object_class=object_class,
                        timestamp=at,
                    )
                )

                active_zone_ids: set[str] = set()
                zone_durations: dict[str, float] = {}
                spatial: list[SpatialEvent] = []

                ref_key = (camera_id, track_id_int)
                contact_uncertainty = 0.0
                observation_gap_sec = 0.0
                identity_confidence = 1.0
                try:
                    if self.ground_contact is not None:
                        estimate = self.ground_contact.estimate(
                            camera_id=camera_id,
                            track_id=track_id_int,
                            bbox=bbox,
                            frame_size=frame_size,
                            timestamp=float(detection["timestamp"]),
                            object_class=object_class,
                            observed=bool(observed),
                        )
                        point = estimate.estimated_ground_contact
                        raw_point = estimate.raw_reference_point
                        contact_uncertainty = float(estimate.reference_point_uncertainty)
                        ref = ReferencePoint(
                            raw=raw_point,
                            stabilized=point,
                            geometry_kind="estimated",
                            family=estimate.family,
                        )
                    else:
                        ref = build_reference(
                            bbox,
                            frame_size,
                            object_class=object_class,
                            previous_stabilized=self._ref_prev.get(ref_key),
                        )
                        point = ref.stabilized
                        raw_point = ref.raw
                    self._ref_prev[ref_key] = point
                except ValueError:
                    point = None
                    raw_point = None
                    ref = None

                if self.trajectory_reliability is not None and point is not None:
                    box_t = (
                        float(bbox[0]),
                        float(bbox[1]),
                        float(bbox[2]),
                        float(bbox[3]),
                    )
                    rel = self.trajectory_reliability.observe(
                        camera_id=camera_id,
                        track_id=track_id_int,
                        timestamp=float(detection["timestamp"]),
                        raw=raw_point or point,
                        stabilized=point,
                        bbox=box_t,
                        observed=bool(observed),
                    )
                    observation_gap_sec = float(rel.last_gap_sec or 0.0)
                    if rel.continuity == "lost":
                        identity_confidence = 0.35
                    elif rel.occluded:
                        identity_confidence = 0.70
                    if raw_point is not None and point is not None:
                        drift = (
                            (raw_point[0] - point[0]) ** 2 + (raw_point[1] - point[1]) ** 2
                        ) ** 0.5
                        contact_uncertainty = max(contact_uncertainty, min(1.0, drift / 0.04))
                    # Trajectory stabilization: if the current box jump is inconsistent
                    # with recent observed motion, keep the last confirmed contact for
                    # spatial tests. Predicted samples never become the event point.
                    observed_pts = [o for o in rel.observations if o.observed]
                    if (
                        observed
                        and rel.direction_consistency < 0.15
                        and contact_uncertainty >= 0.55
                        and len(observed_pts) >= 2
                    ):
                        point = observed_pts[-2].stabilized

                traj_pts: tuple[tuple[float, float], ...] = ()
                if point is not None and observed:
                    traj = self.trajectories.observe(
                        camera_id=camera_id,
                        track_id=track_id_int,
                        raw=raw_point or point,
                        stabilized=point,
                        at=at,
                        frame_seq=int(frame_seq) if frame_seq is not None else None,
                        valid=True,
                    )
                    traj_pts = tuple(traj.recent_points(8))

                for zone in enabled_zones:
                    if self._use_ground_contact and point is not None:
                        inside = point_in_polygon(point, zone.points_json)
                    else:
                        inside = detection_in_zone(bbox, frame_size, zone.points_json)
                    dwell_thr = dwell_by_zone.get(zone.id)
                    transitions = self.tracker.update(
                        camera_id=camera_id,
                        track_id=track_id_int,
                        zone_id=zone.id,
                        object_class=object_class,
                        inside=inside,
                        at=at,
                        dwell_threshold_sec=dwell_thr,
                        point=point,
                        bbox=tuple(float(v) for v in bbox[:4]) if bbox is not None and len(bbox) >= 4 else None,
                    )
                    for tr in transitions:
                        if tr.kind == "zone_presence":
                            active_zone_ids.add(zone.id)
                            zone_durations[zone.id] = tr.duration_seconds
                        if tr.occurrence_id and tr.occurrence_id in self._spatial_seen:
                            continue
                        if tr.occurrence_id:
                            self._spatial_seen.add(tr.occurrence_id)
                        confirm = None
                        if tr.kind == "zone_enter":
                            confirm = tr.reason or "outside_to_inside"
                        elif tr.kind == "appeared_inside":
                            confirm = tr.reason or "first_observation_inside"
                        elif tr.kind == "track_lost":
                            confirm = "tracking_loss_without_exit"
                        spatial.append(
                            SpatialEvent(
                                kind=tr.kind,  # type: ignore[arg-type]
                                camera_id=camera_id,
                                track_id=track_id_int,
                                object_class=object_class,
                                confidence=confidence,
                                timestamp=at,
                                zone_id=tr.zone_id,
                                duration_seconds=tr.duration_seconds,
                                occurrence_id=tr.occurrence_id,
                                point=point,
                                object_family=object_family if isinstance(object_family, str) else None,
                                stabilized_class=object_class,
                                raw_class=raw_class,
                                geometry_id=zone.id,
                                geometry_snapshot=list(zone.points_json or [])
                                if isinstance(zone.points_json, list)
                                else None,
                                frame_seq=int(frame_seq) if frame_seq is not None else None,
                                trajectory=traj_pts,
                                observation_valid=bool(observed),
                                confirmation_reason=confirm,
                                geometry_kind=ref.geometry_kind if ref else "estimated",
                            )
                        )

                if point is not None:
                    slack = edge_slack_from_bbox(bbox, frame_size)
                    for ln in enabled_lines:
                        if self.crossing_verifier is not None:
                            verified = self.crossing_verifier.update(
                                camera_id=camera_id,
                                track_id=track_id_int,
                                line_id=ln.id,
                                points=list(ln.points_json or []),
                                point=point,
                                at=at,
                                observed=bool(observed),
                                uncertainty=contact_uncertainty,
                                observation_gap_sec=observation_gap_sec,
                                identity_confidence=identity_confidence,
                                predicted_only=not bool(observed),
                            )
                            cross = verified.transition
                            if verified.rejection_reason:
                                frame_rejections.append(
                                    {
                                        "line_id": ln.id,
                                        "track_id": track_id_int,
                                        "reason": verified.rejection_reason,
                                        "point": verified.point,
                                        "prev_point": verified.prev_point,
                                        "state": verified.state,
                                        "frame_seq": frame_seq,
                                    }
                                )
                        else:
                            cross = self.line_tracker.update(
                                camera_id=camera_id,
                                track_id=track_id_int,
                                line_id=ln.id,
                                points=list(ln.points_json or []),
                                point=point,
                                at=at,
                                observed=bool(observed),
                                edge_slack=slack,
                            )
                            for rej in self.line_tracker.last_rejections:
                                frame_rejections.append(
                                    {
                                        "line_id": rej.line_id,
                                        "track_id": track_id_int,
                                        "reason": rej.rejection_reason,
                                        "point": rej.point,
                                        "prev_point": rej.prev_point,
                                        "direction": rej.direction,
                                        "frame_seq": frame_seq,
                                    }
                                )
                        if cross is None:
                            continue
                        # A rider is one road user. Count the motorcycle/bicycle crossing,
                        # not a second person crossing from the overlapping rider box.
                        if object_class == "person" and track_id_int in rider_tracks:
                            continue
                        if cross.occurrence_id in self._spatial_seen:
                            continue
                        self._spatial_seen.add(cross.occurrence_id)
                        spatial.append(
                            SpatialEvent(
                                kind="line_cross",
                                camera_id=camera_id,
                                track_id=track_id_int,
                                object_class=object_class,
                                confidence=confidence,
                                timestamp=at,
                                line_id=cross.line_id,
                                direction=cross.direction,
                                point=cross.point,
                                occurrence_id=cross.occurrence_id,
                                object_family=object_family if isinstance(object_family, str) else None,
                                stabilized_class=object_class,
                                raw_class=raw_class,
                                geometry_id=ln.id,
                                geometry_snapshot=list(ln.points_json or []),
                                frame_seq=int(frame_seq) if frame_seq is not None else None,
                                prev_point=cross.prev_point,
                                intersection_point=cross.intersection,
                                trajectory=traj_pts,
                                observation_valid=bool(observed),
                                confirmation_reason="finite_segment_intersection",
                                geometry_kind=ref.geometry_kind if ref else "estimated",
                            )
                        )

                all_spatial.extend(spatial)
                self.last_diagnostics = {
                    "camera_id": camera_id,
                    "rejections": frame_rejections[-50:],
                    "spatial_count": len(all_spatial),
                }
                try:
                    from reliability_trace import snapshot, trace_enabled

                    if trace_enabled():
                        self.last_diagnostics["reliability_trace"] = snapshot()[-80:]
                        self.last_diagnostics["reliability_trace_enabled"] = True
                except Exception:
                    pass

                # Leaving a zone clears per-track presence/dwell cooldown so a later
                # re-entry can alert again without waiting out the previous stay.
                if track_id_int is not None:
                    for ev in spatial:
                        if ev.kind != "zone_exit":
                            continue
                        for snap in _snapshots():
                            if snap.conditions.get("zone_id") != ev.zone_id:
                                continue
                            if uses_per_track_cooldown(infer_trigger(snap.conditions)):
                                self._rule_track_cooldown.pop((snap.id, track_id_int), None)

                # Update unique counters for count_threshold rules when a relevant spatial event fires
                threshold_fires: dict[str, dict[str, Any]] = {}
                snaps = _snapshots(track_id_int)
                for rule in snaps:
                    if not rule.enabled:
                        continue
                    if infer_trigger(rule.conditions) != "count_threshold":
                        continue
                    # Count on enter or line_cross matching this rule's target
                    relevant = False
                    for ev in spatial:
                        if rule.conditions.get("line_id"):
                            if (
                                ev.kind == "line_cross"
                                and ev.line_id == rule.conditions.get("line_id")
                                and (
                                    not rule.conditions.get("direction")
                                    or rule.conditions.get("direction") == "any"
                                    or rule.conditions.get("direction") == ev.direction
                                )
                            ):
                                relevant = True
                                break
                        elif rule.conditions.get("zone_id"):
                            agg = aggregation_from_conditions(rule.conditions)
                            want_kind = "zone_exit" if agg.get("count_on") == "zone_exit" else "zone_enter"
                            if ev.kind == want_kind and ev.zone_id == rule.conditions.get("zone_id"):
                                relevant = True
                                break
                    if not relevant:
                        continue
                    if not class_matches_filter(
                        object_class,
                        object_classes=rule.conditions.get("object_classes") or [],
                        object_families=rule.conditions.get("object_families") or [],
                    ):
                        continue
                    if rule.conditions.get("camera_id") and rule.conditions["camera_id"] != camera_id:
                        continue

                    agg = aggregation_from_conditions(rule.conditions)
                    thr = agg.get("threshold")
                    if thr is None:
                        continue
                    key = counter_key_for_rule(rule, DetectionContext(
                        camera_id=camera_id,
                        object_class=object_class,
                        track_id=track_id_int,
                        confidence=confidence,
                        timestamp=at,
                        active_zone_ids=frozenset(),
                        zone_durations={},
                        camera_enabled=True,
                        enabled_zone_ids=frozenset(),
                        object_family=object_family if isinstance(object_family, str) else None,
                        stabilized_class=object_class,
                        raw_class=raw_class,
                    ))
                    _count, fire = self.counters.observe(
                        key=key,
                        track_id=track_id_int,
                        at=at,
                        window_seconds=int(agg["window_seconds"]) if agg.get("window_seconds") else None,
                        operator=str(agg.get("operator") or "gte"),
                        threshold=float(thr),
                    )
                    if fire is not None:
                        threshold_fires[key] = {
                            "count": fire.count,
                            "threshold": fire.threshold,
                            "operator": fire.operator,
                            "window_seconds": fire.window_seconds,
                        }

                ctx = DetectionContext(
                    camera_id=camera_id,
                    object_class=object_class,
                    track_id=track_id_int,
                    confidence=confidence,
                    timestamp=at,
                    active_zone_ids=frozenset(active_zone_ids),
                    zone_durations=zone_durations,
                    camera_enabled=True,
                    enabled_zone_ids=enabled_zone_ids,
                    zone_names=zone_names,
                    line_names=line_names,
                    spatial_events=tuple(spatial),
                    threshold_fires=threshold_fires or None,
                    object_family=object_family if isinstance(object_family, str) else None,
                    stabilized_class=object_class,
                    raw_class=raw_class,
                )
                matches = evaluate_rules(snaps, ctx)

                for match in matches:
                    rule_snap = next((r for r in snaps if r.id == match.rule_id), None)
                    if rule_snap is not None:
                        match = _enrich_running_count(
                            match,
                            rule=rule_snap,
                            ctx=ctx,
                            counters=self.counters,
                            track_id=track_id_int,
                            at=at,
                        )
                    dedupe = match.dedupe_key or f"{match.rule_id}:{track_id_int}"
                    if once_per_track and dedupe in fired:
                        continue
                    if once_per_track:
                        fired.add(dedupe)

                    event_id = f"evt_{uuid.uuid4().hex[:12]}"
                    video_ts = detection.get("video_timestamp_sec")
                    matching_spatial = next(
                        (s for s in spatial if s.kind == match.spatial_event or (
                            match.line_id and s.line_id == match.line_id and s.kind == "line_cross"
                        )),
                        None,
                    )
                    payload: dict[str, Any] = {
                        "detection": detection,
                        "duration_seconds": match.duration_seconds,
                        "rule_name": match.rule_name,
                        "actions": actions_by_rule.get(match.rule_id, []),
                        "spatial_event": match.spatial_event,
                        "track_id": track_id_int,
                        "object_family": object_family,
                        "stabilized_class": object_class,
                        "raw_class": raw_class,
                    }
                    if matching_spatial is not None:
                        payload["spatial_diagnostic"] = matching_spatial.diagnostic_dict()
                        if matching_spatial.intersection_point:
                            payload["intersection_point"] = matching_spatial.intersection_point
                        if matching_spatial.prev_point:
                            payload["prev_point"] = matching_spatial.prev_point
                    if video_ts is not None:
                        payload["video_timestamp_sec"] = video_ts
                    if match.zone_id:
                        payload["zone_id"] = match.zone_id
                    if match.line_id:
                        payload["line_id"] = match.line_id
                    if match.direction:
                        payload["direction"] = match.direction
                    if match.count is not None:
                        payload["count"] = match.count
                        payload["threshold"] = match.threshold
                        payload["window_seconds"] = match.window_seconds
                        payload["operator"] = match.operator
                        if rule_snap is not None and rule_snap.conditions.get("running_count"):
                            payload["running_count"] = True

                    if match_sink is not None:
                        # Draft test: record only (cooldown state stays in-memory).
                        match_sink.append(
                            _dry_run_record(
                                match,
                                payload,
                                at=at,
                                object_class=object_class,
                                track_id=track_id_int,
                                confidence=confidence,
                            )
                        )
                        last_triggered[match.rule_id] = at
                        if rule_snap is not None and track_id_int is not None:
                            if uses_per_track_cooldown(infer_trigger(rule_snap.conditions)):
                                self._rule_track_cooldown[(match.rule_id, track_id_int)] = at
                        continue

                    geom_pts = None
                    geom_rev = None
                    if matching_spatial is not None and getattr(matching_spatial, "geometry_snapshot", None):
                        geom_pts = matching_spatial.geometry_snapshot
                    if match.zone_id:
                        zobj = next((z for z in enabled_zones if z.id == match.zone_id), None)
                        if geom_pts is None and zobj is not None:
                            geom_pts = list(zobj.points_json)
                        geom_rev = getattr(zobj, "revision", None) if zobj is not None else None
                    elif match.line_id:
                        lobj = next((ln for ln in enabled_lines if ln.id == match.line_id), None)
                        if geom_pts is None and lobj is not None:
                            geom_pts = list(lobj.points_json)
                        geom_rev = getattr(lobj, "revision", None) if lobj is not None else None
                    traj = None
                    conf_reason = None
                    if matching_spatial is not None:
                        diag = matching_spatial.diagnostic_dict()
                        traj = diag.get("trajectory")
                        conf_reason = diag.get("confirmation_reason")
                    context = build_historical_context(
                        camera_id=camera_id,
                        camera_name=getattr(camera, "name", None),
                        match=match,
                        rule_snap=rule_snap,
                        object_class=object_class,
                        object_family=object_family if isinstance(object_family, str) else None,
                        zone_id=match.zone_id,
                        zone_name=zone_names.get(match.zone_id) if match.zone_id else None,
                        line_id=match.line_id,
                        line_name=line_names.get(match.line_id) if match.line_id else None,
                        geometry_points=geom_pts,
                        geometry_revision=geom_rev,
                        direction=match.direction,
                        confirmation_reason=conf_reason,
                        trajectory=traj,
                        trigger_at_iso=at.isoformat(),
                    )
                    event = Event(
                        id=event_id,
                        camera_id=camera_id,
                        rule_id=match.rule_id,
                        type=match.event_type,
                        severity=match.severity,
                        object_class=object_class,
                        track_id=track_id_int,
                        zone_id=match.zone_id,
                        confidence=confidence,
                        started_at=at,
                        ended_at=None,
                        state="new",
                        message_he=match.message_he,
                        payload_json=payload,
                        context_json=context,
                        revision=1,
                        # Run ownership is fixed at create time (not during Event Media).
                        source_analysis_run_id=analysis_run_id,
                    )
                    session.add(event)
                    await record_system_created(session, event)
                    rule_row = rule_row_by_id.get(match.rule_id)
                    if rule_row is not None:
                        rule_row.last_triggered_at = at
                    last_triggered[match.rule_id] = at
                    if rule_snap is not None and track_id_int is not None:
                        if uses_per_track_cooldown(infer_trigger(rule_snap.conditions)):
                            self._rule_track_cooldown[(match.rule_id, track_id_int)] = at
                    created_ids.append(event_id)

            # Close stale / end-of-video presences → metrics AND zone_exit / count rules.
            # Previously exits here were metrics-only, so objects still inside at video end
            # never triggered zone_exit alerts (H1).
            if last_at is not None and (finalize or allow_stale_expiry):
                closed = (
                    self.tracker.flush_camera(camera_id, now=last_at)
                    if finalize
                    else self.tracker.expire_stale(
                        camera_id=camera_id, now=last_at, max_gap_sec=self.stale_track_gap_sec
                    )
                )
            else:
                closed = []

            if last_at is not None:
                for tid, cls, tr in closed:
                    exit_at = tr.entered_at + timedelta(seconds=tr.duration_seconds)
                    kind = tr.kind if tr.kind in ("zone_exit", "track_lost") else "zone_exit"
                    spat = SpatialEvent(
                        kind=kind,  # type: ignore[arg-type]
                        camera_id=camera_id,
                        track_id=int(tid),
                        object_class=cls,
                        confidence=0.0,
                        timestamp=exit_at,
                        zone_id=tr.zone_id,
                        duration_seconds=tr.duration_seconds,
                        occurrence_id=tr.occurrence_id,
                        object_family=family_of(cls),
                        stabilized_class=cls,
                        confirmation_reason=(
                            "tracking_loss_without_exit"
                            if kind == "track_lost"
                            else "inside_to_outside"
                        ),
                    )
                    all_spatial.append(spat)

                    # Metrics: only confirmed zone_exit counts as exit (not track_lost).
                    # Product alerts only when enabled and kind is zone_exit.
                    if not emit_exit_rules or kind != "zone_exit":
                        continue

                    # Clear per-track presence/dwell cooldown for this zone stay.
                    tid_int = int(tid)
                    for snap in _snapshots():
                        if snap.conditions.get("zone_id") != tr.zone_id:
                            continue
                        if uses_per_track_cooldown(infer_trigger(snap.conditions)):
                            self._rule_track_cooldown.pop((snap.id, tid_int), None)

                    snaps = _snapshots(tid_int)
                    threshold_fires: dict[str, dict[str, Any]] = {}
                    for rule in snaps:
                        if not rule.enabled:
                            continue
                        if infer_trigger(rule.conditions) != "count_threshold":
                            continue
                        agg = aggregation_from_conditions(rule.conditions)
                        if agg.get("count_on") != "zone_exit":
                            continue
                        if rule.conditions.get("zone_id") != tr.zone_id:
                            continue
                        if not class_matches_filter(
                            cls,
                            object_classes=rule.conditions.get("object_classes") or [],
                            object_families=rule.conditions.get("object_families") or [],
                        ):
                            continue
                        if rule.conditions.get("camera_id") and rule.conditions["camera_id"] != camera_id:
                            continue
                        thr = agg.get("threshold")
                        if thr is None:
                            continue
                        key = counter_key_for_rule(
                            rule,
                            DetectionContext(
                                camera_id=camera_id,
                                object_class=cls,
                                track_id=int(tid),
                                confidence=0.0,
                                timestamp=exit_at,
                                active_zone_ids=frozenset(),
                                zone_durations={},
                                camera_enabled=True,
                                enabled_zone_ids=enabled_zone_ids,
                                object_family=family_of(cls),
                                stabilized_class=cls,
                            ),
                        )
                        _count, fire = self.counters.observe(
                            key=key,
                            track_id=int(tid),
                            at=exit_at,
                            window_seconds=int(agg["window_seconds"]) if agg.get("window_seconds") else None,
                            operator=str(agg.get("operator") or "gte"),
                            threshold=float(thr),
                        )
                        if fire is not None:
                            threshold_fires[key] = {
                                "count": fire.count,
                                "threshold": fire.threshold,
                                "operator": fire.operator,
                                "window_seconds": fire.window_seconds,
                            }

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
                        threshold_fires=threshold_fires or None,
                    )
                    matches = evaluate_rules(snaps, ctx)
                    for match in matches:
                        rule_snap = next((r for r in snaps if r.id == match.rule_id), None)
                        if rule_snap is not None:
                            match = _enrich_running_count(
                                match,
                                rule=rule_snap,
                                ctx=ctx,
                                counters=self.counters,
                                track_id=int(tid),
                                at=exit_at,
                            )
                        dedupe = match.dedupe_key or f"{match.rule_id}:{tid}"
                        if once_per_track and dedupe in fired:
                            continue
                        if once_per_track:
                            fired.add(dedupe)

                        event_id = f"evt_{uuid.uuid4().hex[:12]}"
                        video_ts = _video_ts_for_track(valid, track_id=int(tid), exit_at=exit_at)
                        payload: dict[str, Any] = {
                            "duration_seconds": match.duration_seconds,
                            "rule_name": match.rule_name,
                            "actions": actions_by_rule.get(match.rule_id, []),
                            "spatial_event": match.spatial_event,
                            "track_id": int(tid),
                            "finalized": bool(finalize),
                        }
                        if video_ts is not None:
                            payload["video_timestamp_sec"] = video_ts
                        if match.zone_id:
                            payload["zone_id"] = match.zone_id
                        if match.line_id:
                            payload["line_id"] = match.line_id
                        if match.direction:
                            payload["direction"] = match.direction
                        if match.count is not None:
                            payload["count"] = match.count
                            payload["threshold"] = match.threshold
                            payload["window_seconds"] = match.window_seconds
                            payload["operator"] = match.operator
                            if rule_snap is not None and rule_snap.conditions.get("running_count"):
                                payload["running_count"] = True

                        if match_sink is not None:
                            match_sink.append(
                                _dry_run_record(
                                    match,
                                    payload,
                                    at=exit_at,
                                    object_class=cls,
                                    track_id=int(tid),
                                    confidence=0.0,
                                )
                            )
                            last_triggered[match.rule_id] = exit_at
                            continue

                        event = Event(
                            id=event_id,
                            camera_id=camera_id,
                            rule_id=match.rule_id,
                            type=match.event_type,
                            severity=match.severity,
                            object_class=cls,
                            track_id=int(tid),
                            zone_id=match.zone_id,
                            confidence=0.0,
                            started_at=exit_at,
                            ended_at=None,
                            state="new",
                            message_he=match.message_he,
                            payload_json=payload,
                            context_json={
                                "camera_id": camera_id,
                                "camera_name": getattr(camera, "name", None),
                                "rule_id": match.rule_id,
                                "rule_name": match.rule_name,
                                "event_type": match.event_type,
                                "severity": match.severity,
                                "object_class": cls,
                                "zone_id": match.zone_id,
                                "trigger_at": exit_at.isoformat(),
                            },
                            revision=1,
                            source_analysis_run_id=analysis_run_id,
                        )
                        session.add(event)
                        await record_system_created(session, event)
                        rule_row = rule_row_by_id.get(match.rule_id)
                        if rule_row is not None:
                            rule_row.last_triggered_at = exit_at
                        last_triggered[match.rule_id] = exit_at
                        created_ids.append(event_id)

                if finalize:
                    self._clear_spatial_camera(camera_id)
                    if analysis_run_id:
                        self.clear_run_dedupe(analysis_run_id)

            t_eval = time.perf_counter()
            t_metrics = t_eval
            t_commit = t_eval
            if match_sink is None:
                try:
                    await self.metrics.ingest(
                        session,
                        spatial_events=all_spatial,
                        observations=observations,
                        ctx=metrics_ctx,
                    )
                    if last_at is not None:
                        await self.metrics.note_analysis(
                            session,
                            camera_id=camera_id,
                            at=last_at,
                            ctx=metrics_ctx,
                            available=True,
                        )
                except Exception:  # metrics must never break event creation
                    logger.exception(
                        "metrics_ingest_failed camera=%s scope=%s", camera_id, metrics_scope
                    )

                t_metrics = time.perf_counter()
                await session.commit()
                t_commit = time.perf_counter()
            else:
                t_commit = time.perf_counter()
            self.last_batch_stages_ms = {
                "db_load": round((t_db - t_batch) * 1000.0, 2),
                "spatial_rules": round((t_eval - t_db) * 1000.0, 2),
                "metrics": round((t_metrics - t_eval) * 1000.0, 2),
                "db_commit": round((t_commit - t_metrics) * 1000.0, 2),
                "batch_total": round((t_commit - t_batch) * 1000.0, 2),
            }
            self._last_batch_spatial = list(all_spatial)
            if created_ids:
                logger.info(
                    "batch_events_created camera=%s detections=%s events=%s once_per_track=%s",
                    camera_id,
                    len(valid),
                    len(created_ids),
                    once_per_track,
                )
            return created_ids

    async def finalize_stream(
        self,
        camera_id: str,
        *,
        at: datetime | None = None,
        metrics_scope: str = "video_lab",
        analysis_run_id: str | None = None,
        emit_exit_rules: bool = False,
    ) -> list[str]:
        """Close open zone/line state at end-of-stream or operator stop.

        By default does **not** emit physical ``zone_exit`` product alerts
        (objects still inside when the video ends are not real exits).
        Metrics still receive flushed occupancy/dwell sessions.
        """
        now = at or datetime.now(UTC)
        # Dummy detection so handle_batch can resolve camera + run finalize path.
        # Prefer a no-op when tracker already empty.
        closed_preview = self.tracker.flush_camera(camera_id, now=now)
        # Re-open flushed states temporarily so handle_batch finalize can process
        # them through the shared path — actually flush already cleared them.
        # Re-inject via expire path: restore by calling handle_batch with finalize
        # on an empty list is impossible. Process metrics-only here.
        from app.domain.metrics import MetricsContext

        metrics_ctx = MetricsContext(scope=metrics_scope, analysis_run_id=analysis_run_id)
        all_spatial: list[SpatialEvent] = []
        created_ids: list[str] = []

        # flush_camera already ran — closed_preview has the exits
        for tid, cls, tr in closed_preview:
            exit_at = tr.entered_at + timedelta(seconds=tr.duration_seconds)
            kind = tr.kind if tr.kind in ("zone_exit", "track_lost") else "zone_exit"
            all_spatial.append(
                SpatialEvent(
                    kind=kind,  # type: ignore[arg-type]
                    camera_id=camera_id,
                    track_id=int(tid),
                    object_class=cls,
                    confidence=0.0,
                    timestamp=exit_at,
                    zone_id=tr.zone_id,
                    duration_seconds=tr.duration_seconds,
                    occurrence_id=tr.occurrence_id,
                )
            )

        async with self._session_factory() as session:
            assert isinstance(session, AsyncSession)
            if emit_exit_rules and closed_preview:
                zones_result = await session.execute(select(Zone).where(Zone.camera_id == camera_id))
                zones = list(zones_result.scalars().all())
                enabled_zone_ids = frozenset(
                    z.id for z in zones if z.enabled and z.kind == "polygon"
                )
                zone_names = {z.id: z.name for z in zones}
                lines_result = await session.execute(select(Line).where(Line.camera_id == camera_id))
                lines = list(lines_result.scalars().all())
                line_names = {ln.id: ln.name for ln in lines}
                rules_result = await session.execute(select(Rule))
                rule_rows = list(rules_result.scalars().all())
                last_triggered: dict[str, datetime | None] = {
                    r.id: r.last_triggered_at for r in rule_rows
                }
                actions_by_rule = {r.id: list(r.actions_json or []) for r in rule_rows}
                rule_row_by_id = {r.id: r for r in rule_rows}
                snaps = [
                    RuleSnapshot(
                        id=r.id,
                        name=r.name,
                        enabled=r.enabled,
                        conditions=dict(r.conditions_json or {}),
                        actions=actions_by_rule[r.id],
                        cooldown_seconds=int(r.cooldown_seconds or 0),
                        last_triggered_at=last_triggered.get(r.id),
                    )
                    for r in rule_rows
                ]
                fired = (
                    self._run_fired.setdefault(analysis_run_id, set())
                    if analysis_run_id
                    else set()
                )
                for tid, cls, tr in closed_preview:
                    tid_int = int(tid)
                    for r in snaps:
                        if r.conditions.get("zone_id") == tr.zone_id and uses_per_track_cooldown(
                            infer_trigger(r.conditions)
                        ):
                            self._rule_track_cooldown.pop((r.id, tid_int), None)
                    exit_at = tr.entered_at + timedelta(seconds=tr.duration_seconds)
                    spat = SpatialEvent(
                        kind="zone_exit",
                        camera_id=camera_id,
                        track_id=tid_int,
                        object_class=cls,
                        confidence=0.0,
                        timestamp=exit_at,
                        zone_id=tr.zone_id,
                        duration_seconds=tr.duration_seconds,
                        occurrence_id=tr.occurrence_id,
                    )
                    ctx = DetectionContext(
                        camera_id=camera_id,
                        object_class=cls,
                        track_id=tid_int,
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
                    for match in evaluate_rules(snaps, ctx):
                        dedupe = match.dedupe_key or f"{match.rule_id}:{tid}"
                        if dedupe in fired:
                            continue
                        fired.add(dedupe)
                        event_id = f"evt_{uuid.uuid4().hex[:12]}"
                        event = Event(
                            id=event_id,
                            camera_id=camera_id,
                            rule_id=match.rule_id,
                            type=match.event_type,
                            severity=match.severity,
                            object_class=cls,
                            track_id=int(tid),
                            zone_id=match.zone_id,
                            confidence=0.0,
                            started_at=exit_at,
                            ended_at=None,
                            state="new",
                            message_he=match.message_he,
                            payload_json={
                                "duration_seconds": match.duration_seconds,
                                "rule_name": match.rule_name,
                                "actions": actions_by_rule.get(match.rule_id, []),
                                "spatial_event": match.spatial_event,
                                "track_id": int(tid),
                                "finalized": True,
                                "stream_end": True,
                            },
                            context_json={
                                "camera_id": camera_id,
                                "rule_id": match.rule_id,
                                "rule_name": match.rule_name,
                                "event_type": match.event_type,
                                "severity": match.severity,
                                "object_class": cls,
                                "zone_id": match.zone_id,
                                "trigger_at": exit_at.isoformat(),
                            },
                            revision=1,
                            source_analysis_run_id=analysis_run_id,
                        )
                        session.add(event)
                        await record_system_created(session, event)
                        rule_row = rule_row_by_id.get(match.rule_id)
                        if rule_row is not None:
                            rule_row.last_triggered_at = exit_at
                        created_ids.append(event_id)

            try:
                await self.metrics.ingest(
                    session,
                    spatial_events=all_spatial,
                    observations=[],
                    ctx=metrics_ctx,
                )
                await self.metrics.note_analysis(
                    session,
                    camera_id=camera_id,
                    at=now,
                    ctx=metrics_ctx,
                    available=False,
                    reason="stream_finalized",
                )
            except Exception:
                logger.exception("finalize_stream_metrics_failed camera=%s", camera_id)

            await session.commit()

        self._clear_spatial_camera(camera_id)
        if analysis_run_id:
            self.clear_run_dedupe(analysis_run_id)
        return created_ids
