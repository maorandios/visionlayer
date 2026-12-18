"""Metrics Engine: turns spatial events into persistent, idempotent metric samples.

Flow:  SpatialEvent / TrackObservation → MetricsEngine.ingest → metric_samples (+ ledger, state)

Design notes
------------
* Every applied contribution is recorded in ``metric_ledger`` under a deterministic
  ``source_key`` = ``scope|run|<occurrence>|<metric>``. Re-ingesting the same spatial
  event (same occurrence_id) is a no-op → idempotent.
* Samples are keyed by ``sample_key`` (scope, run, metric, dims, bucket, bucket_start)
  and accumulate ``value`` / ``count`` / ``sum`` / ``min`` / ``max``.
* Buckets: ``minute``, ``hour`` and ``day`` are written now; the schema allows ``week``/``month``.
* Bucket boundaries follow the configured local timezone (default Asia/Jerusalem),
  stored as aware UTC instants.
* ``scope`` isolates test data: Video Lab writes ``video_lab`` + ``analysis_run_id`` so
  repeated analysis never inflates ``production`` totals.
"""

from __future__ import annotations

import uuid
from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.models import (
    Line,
    MetricCoverageInterval,
    MetricDwellSession,
    MetricLedger,
    MetricOccupancySegment,
    MetricSample,
    MetricState,
    Zone,
)
from app.domain.spatial import SpatialEvent
from app.domain.vision_capabilities import VEHICLE_CLASSES

SCOPE_PRODUCTION = "production"
SCOPE_VIDEO_LAB = "video_lab"

BUCKETS: tuple[str, ...] = ("minute", "hour", "day")

# A gap longer than this is treated as analysis downtime. Occupancy is not extended across it.
MAX_OCCUPANCY_GAP_SEC = 15.0

METRIC_ZONE_ENTRIES = "zone_entries"
METRIC_ZONE_EXITS = "zone_exits"
METRIC_LINE_CROSSINGS = "line_crossings"
METRIC_UNIQUE_OBJECTS = "unique_objects"
METRIC_DWELL = "dwell"  # count = sessions, sum_value = total seconds, max_value = longest
METRIC_OCCUPANCY_PEAK = "occupancy_peak"  # max_value = peak occupancy, peak_at = when
METRIC_OCCUPANCY_INTEGRAL = "occupancy_integral"  # sum_value = occupancy*seconds, count = seconds

ALL_METRIC_TYPES: tuple[str, ...] = (
    METRIC_ZONE_ENTRIES,
    METRIC_ZONE_EXITS,
    METRIC_LINE_CROSSINGS,
    METRIC_UNIQUE_OBJECTS,
    METRIC_DWELL,
    METRIC_OCCUPANCY_PEAK,
    METRIC_OCCUPANCY_INTEGRAL,
)

_LEDGER_CACHE_MAX = 50_000


@dataclass(frozen=True, slots=True)
class MetricsContext:
    scope: str = SCOPE_PRODUCTION
    analysis_run_id: str | None = None
    site_id: str | None = None


@dataclass(frozen=True, slots=True)
class TrackObservation:
    """One detection frame of a tracked object (used for unique-object counting)."""

    camera_id: str
    track_id: int
    object_class: str
    timestamp: datetime


@dataclass(slots=True)
class _Delta:
    value: float = 0.0
    count: int = 0
    sum_value: float = 0.0
    min_value: float | None = None
    max_value: float | None = None
    peak_at: datetime | None = None

    def add(self, *, value: float = 0.0, count: int = 0, sample: float | None = None, at: datetime | None = None) -> None:
        self.value += value
        self.count += count
        if sample is not None:
            self.sum_value += sample
            if self.min_value is None or sample < self.min_value:
                self.min_value = sample
            if self.max_value is None or sample > self.max_value:
                self.max_value = sample
                self.peak_at = at


@dataclass(slots=True)
class _SampleRef:
    scope: str
    analysis_run_id: str | None
    metric_type: str
    site_id: str | None
    camera_id: str | None
    zone_id: str | None
    line_id: str | None
    object_class: str | None
    direction: str | None
    geometry_revision: int | None
    bucket: str
    bucket_start: datetime
    delta: _Delta = field(default_factory=_Delta)

    @property
    def key(self) -> str:
        return "|".join(
            [
                self.scope,
                self.analysis_run_id or "-",
                self.metric_type,
                self.site_id or "-",
                self.camera_id or "-",
                self.zone_id or "-",
                self.line_id or "-",
                self.object_class or "-",
                self.direction or "-",
                str(self.geometry_revision) if self.geometry_revision is not None else "-",
                self.bucket,
                self.bucket_start.isoformat(),
            ]
        )


@dataclass(slots=True)
class OccupancyState:
    active: dict[str, str] = field(default_factory=dict)  # track_id -> object_class
    entered_at: dict[str, str] = field(default_factory=dict)  # track_id -> iso
    current: int = 0
    peak: int = 0
    peak_at: str | None = None
    updated_at: str | None = None
    accrued_until: str | None = None
    segment_started_at: str | None = None
    geometry_revision: int | None = None
    valid: bool = True

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for cls in self.active.values():
            out[cls] = out.get(cls, 0) + 1
        return out

    def to_json(self) -> dict[str, Any]:
        return {
            "active": dict(self.active),
            "entered_at": dict(self.entered_at),
            "current": self.current,
            "peak": self.peak,
            "peak_at": self.peak_at,
            "updated_at": self.updated_at,
            "accrued_until": self.accrued_until,
            "segment_started_at": self.segment_started_at,
            "geometry_revision": self.geometry_revision,
            "valid": self.valid,
        }

    @classmethod
    def from_json(cls, raw: dict[str, Any] | None) -> OccupancyState:
        raw = raw or {}
        return cls(
            active={str(k): str(v) for k, v in dict(raw.get("active") or {}).items()},
            entered_at={str(k): str(v) for k, v in dict(raw.get("entered_at") or {}).items()},
            current=int(raw.get("current") or 0),
            peak=int(raw.get("peak") or 0),
            peak_at=raw.get("peak_at"),
            updated_at=raw.get("updated_at"),
            accrued_until=raw.get("accrued_until"),
            segment_started_at=raw.get("segment_started_at"),
            geometry_revision=raw.get("geometry_revision"),
            valid=bool(raw.get("valid", True)),
        )


def _aware(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt


def occupancy_state_key(ctx: MetricsContext, camera_id: str, zone_id: str) -> str:
    return f"{ctx.scope}|{ctx.analysis_run_id or '-'}|occupancy|{camera_id}|{zone_id}"


class MetricsEngine:
    """Deterministic, idempotent metric accumulator. Safe to re-create (DB is the source of truth)."""

    def __init__(self, *, timezone: str = "Asia/Jerusalem") -> None:
        try:
            self._tz = ZoneInfo(timezone)
        except (ZoneInfoNotFoundError, ValueError):  # pragma: no cover - tz database missing
            self._tz = UTC  # type: ignore[assignment]
        self._ledger_cache: OrderedDict[str, None] = OrderedDict()

    # ------------------------------------------------------------------ buckets
    def bucket_start(self, ts: datetime, bucket: str) -> datetime:
        local = _aware(ts).astimezone(self._tz)
        if bucket == "minute":
            start = local.replace(second=0, microsecond=0)
        elif bucket == "hour":
            start = local.replace(minute=0, second=0, microsecond=0)
        elif bucket == "day":
            start = local.replace(hour=0, minute=0, second=0, microsecond=0)
        elif bucket == "week":
            day0 = local.replace(hour=0, minute=0, second=0, microsecond=0)
            start = day0 - timedelta(days=day0.weekday())
        elif bucket == "month":
            start = local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        else:
            raise ValueError(f"unknown bucket: {bucket}")
        return start.astimezone(UTC)

    # ------------------------------------------------------------------ ledger
    def _remember(self, key: str) -> None:
        self._ledger_cache[key] = None
        if len(self._ledger_cache) > _LEDGER_CACHE_MAX:
            self._ledger_cache.popitem(last=False)

    async def _filter_new(self, session: AsyncSession, keys: list[str]) -> set[str]:
        """Return the subset of keys that have not been applied yet."""
        unknown = [k for k in dict.fromkeys(keys) if k not in self._ledger_cache]
        if not unknown:
            return set()
        existing: set[str] = set()
        chunk = 400
        for i in range(0, len(unknown), chunk):
            part = unknown[i : i + chunk]
            result = await session.execute(
                select(MetricLedger.source_key).where(MetricLedger.source_key.in_(part))
            )
            existing.update(str(k) for k in result.scalars().all())
        for k in existing:
            self._remember(k)
        return {k for k in unknown if k not in existing}

    # ------------------------------------------------------------------ ingest
    async def ingest(
        self,
        session: AsyncSession,
        *,
        spatial_events: Iterable[SpatialEvent] = (),
        observations: Iterable[TrackObservation] = (),
        ctx: MetricsContext | None = None,
    ) -> int:
        """Apply spatial events + observations. Returns number of ledger entries written."""
        ctx = ctx or MetricsContext()
        prefix = f"{ctx.scope}|{ctx.analysis_run_id or '-'}"

        # Occupancy must include appeared_inside (object is inside) without treating it
        # as an observed outside→inside entry (zone_entries stays enter-only).
        # track_lost clears occupancy without counting a physical zone_exit / dwell.
        events = sorted(
            (
                e
                for e in spatial_events
                if e.kind
                in {"zone_enter", "appeared_inside", "zone_exit", "track_lost", "line_cross"}
            ),
            key=lambda e: _aware(e.timestamp),
        )
        obs = sorted(observations, key=lambda o: _aware(o.timestamp))

        # Candidate ledger keys
        ev_keys: list[tuple[str, SpatialEvent]] = []
        for ev in events:
            ev_keys.append((f"{prefix}|{ev.occurrence_id}|{ev.kind}", ev))
        obs_keys: list[tuple[str, TrackObservation]] = []
        seen_obs: set[str] = set()
        for o in obs:
            k = f"{prefix}|unique|{o.camera_id}|{o.object_class}|{o.track_id}"
            if k in seen_obs:
                continue
            seen_obs.add(k)
            obs_keys.append((k, o))

        new_keys = await self._filter_new(session, [k for k, _ in ev_keys] + [k for k, _ in obs_keys])
        if not new_keys:
            return 0

        samples: dict[str, _SampleRef] = {}
        states: dict[str, OccupancyState] = {}

        revision_cache: dict[str, int | None] = {}

        async def revision_for(zone_id: str | None, line_id: str | None) -> int | None:
            key = f"z:{zone_id}" if zone_id else f"l:{line_id}" if line_id else ""
            if not key:
                return None
            if key not in revision_cache:
                if zone_id:
                    zone = await session.get(Zone, zone_id)
                    revision_cache[key] = int(zone.revision or 1) if zone is not None else None
                else:
                    line = await session.get(Line, line_id)
                    revision_cache[key] = int(line.revision or 1) if line is not None else None
            return revision_cache[key]

        def ref(metric: str, at: datetime, **dims: str | int | None) -> list[_SampleRef]:
            out: list[_SampleRef] = []
            rev = dims.get("geometry_revision")
            rev_i = int(rev) if isinstance(rev, int) else None
            for bucket in BUCKETS:
                r = _SampleRef(
                    scope=ctx.scope,
                    analysis_run_id=ctx.analysis_run_id,
                    metric_type=metric,
                    site_id=ctx.site_id,
                    camera_id=dims.get("camera_id") if isinstance(dims.get("camera_id"), str) or dims.get("camera_id") is None else str(dims.get("camera_id")),
                    zone_id=dims.get("zone_id") if isinstance(dims.get("zone_id"), str) or dims.get("zone_id") is None else str(dims.get("zone_id")),
                    line_id=dims.get("line_id") if isinstance(dims.get("line_id"), str) or dims.get("line_id") is None else str(dims.get("line_id")),
                    object_class=dims.get("object_class") if isinstance(dims.get("object_class"), str) or dims.get("object_class") is None else str(dims.get("object_class")),
                    direction=dims.get("direction") if isinstance(dims.get("direction"), str) or dims.get("direction") is None else str(dims.get("direction")),
                    geometry_revision=rev_i,
                    bucket=bucket,
                    bucket_start=self.bucket_start(at, bucket),
                )
                existing = samples.get(r.key)
                if existing is None:
                    samples[r.key] = r
                    existing = r
                out.append(existing)
            return out

        async def occupancy(camera_id: str, zone_id: str) -> OccupancyState:
            key = occupancy_state_key(ctx, camera_id, zone_id)
            st = states.get(key)
            if st is None:
                row = await session.get(MetricState, key)
                st = OccupancyState.from_json(row.value_json if row else None)
                states[key] = st
            return st

        applied = 0

        # Unique objects (first observation of a track per camera/class)
        for key, o in obs_keys:
            if key not in new_keys:
                continue
            at = _aware(o.timestamp)
            for r in ref(METRIC_UNIQUE_OBJECTS, at, camera_id=o.camera_id, object_class=o.object_class):
                r.delta.add(value=1, count=1)
            session.add(MetricLedger(source_key=key, scope=ctx.scope, analysis_run_id=ctx.analysis_run_id))
            self._remember(key)
            applied += 1

        for key, ev in ev_keys:
            if key not in new_keys:
                continue
            at = _aware(ev.timestamp)
            if ev.kind in {"zone_enter", "appeared_inside"} and ev.zone_id:
                rev = await revision_for(ev.zone_id, None)
                if ev.kind == "zone_enter":
                    for r in ref(
                        METRIC_ZONE_ENTRIES,
                        at,
                        camera_id=ev.camera_id,
                        zone_id=ev.zone_id,
                        object_class=ev.object_class,
                        geometry_revision=rev,
                    ):
                        r.delta.add(value=1, count=1)
                st = await occupancy(ev.camera_id, ev.zone_id)
                await self._close_occupancy_until(session, ctx, ev.camera_id, ev.zone_id, st, at, samples)
                st.active[str(ev.track_id)] = ev.object_class
                st.entered_at[str(ev.track_id)] = at.isoformat()
                st.current = len(st.active)
                st.updated_at = at.isoformat()
                st.geometry_revision = rev
                st.segment_started_at = at.isoformat()
                st.accrued_until = at.isoformat()
                st.valid = True
                if st.current > st.peak:
                    st.peak = st.current
                    st.peak_at = at.isoformat()
                for r in ref(
                    METRIC_OCCUPANCY_PEAK, at, camera_id=ev.camera_id, zone_id=ev.zone_id, geometry_revision=rev
                ):
                    r.delta.add(sample=float(st.current), at=at)
            elif ev.kind == "zone_exit" and ev.zone_id:
                rev = await revision_for(ev.zone_id, None)
                for r in ref(
                    METRIC_ZONE_EXITS,
                    at,
                    camera_id=ev.camera_id,
                    zone_id=ev.zone_id,
                    object_class=ev.object_class,
                    geometry_revision=rev,
                ):
                    r.delta.add(value=1, count=1)
                duration = float(ev.duration_seconds or 0.0)
                for r in ref(
                    METRIC_DWELL,
                    at,
                    camera_id=ev.camera_id,
                    zone_id=ev.zone_id,
                    object_class=ev.object_class,
                    geometry_revision=rev,
                ):
                    r.delta.add(value=duration, count=1, sample=duration, at=at)
                session.add(
                    MetricDwellSession(
                        id=f"dws_{uuid.uuid4().hex[:16]}",
                        source_key=key,
                        scope=ctx.scope,
                        analysis_run_id=ctx.analysis_run_id,
                        camera_id=ev.camera_id,
                        zone_id=ev.zone_id,
                        object_class=ev.object_class,
                        geometry_revision=rev,
                        ended_at=at,
                        duration_seconds=duration,
                        completed=True,
                    )
                )
                st = await occupancy(ev.camera_id, ev.zone_id)
                await self._close_occupancy_until(session, ctx, ev.camera_id, ev.zone_id, st, at, samples)
                st.active.pop(str(ev.track_id), None)
                st.entered_at.pop(str(ev.track_id), None)
                st.current = len(st.active)
                st.updated_at = at.isoformat()
                st.geometry_revision = rev
                st.segment_started_at = at.isoformat()
                st.accrued_until = at.isoformat()
                st.valid = True
            elif ev.kind == "track_lost" and ev.zone_id:
                # Observation gap / stale track — drop occupancy only; not a physical exit.
                rev = await revision_for(ev.zone_id, None)
                st = await occupancy(ev.camera_id, ev.zone_id)
                await self._close_occupancy_until(session, ctx, ev.camera_id, ev.zone_id, st, at, samples)
                st.active.pop(str(ev.track_id), None)
                st.entered_at.pop(str(ev.track_id), None)
                st.current = len(st.active)
                st.updated_at = at.isoformat()
                st.geometry_revision = rev
                st.segment_started_at = at.isoformat()
                st.accrued_until = at.isoformat()
                st.valid = True
            elif ev.kind == "line_cross" and ev.line_id:
                rev = await revision_for(None, ev.line_id)
                for r in ref(
                    METRIC_LINE_CROSSINGS,
                    at,
                    camera_id=ev.camera_id,
                    line_id=ev.line_id,
                    object_class=ev.object_class,
                    direction=ev.direction or "any",
                    geometry_revision=rev,
                ):
                    r.delta.add(value=1, count=1)
            else:
                continue
            session.add(MetricLedger(source_key=key, scope=ctx.scope, analysis_run_id=ctx.analysis_run_id))
            self._remember(key)
            applied += 1

        await self._flush_samples(session, samples)
        await self._flush_states(session, ctx, states)
        return applied

    async def _flush_samples(self, session: AsyncSession, samples: dict[str, _SampleRef]) -> None:
        if not samples:
            return
        keys = list(samples.keys())
        rows: dict[str, MetricSample] = {}
        chunk = 400
        for i in range(0, len(keys), chunk):
            part = keys[i : i + chunk]
            result = await session.execute(select(MetricSample).where(MetricSample.sample_key.in_(part)))
            for row in result.scalars().all():
                rows[row.sample_key] = row
        now = datetime.now(UTC)
        for key, r in samples.items():
            d = r.delta
            if d.count == 0 and d.value == 0.0 and d.max_value is None:
                continue
            row = rows.get(key)
            if row is None:
                row = MetricSample(
                    id=f"ms_{uuid.uuid4().hex[:16]}",
                    sample_key=key,
                    scope=r.scope,
                    analysis_run_id=r.analysis_run_id,
                    metric_type=r.metric_type,
                    site_id=r.site_id,
                    camera_id=r.camera_id,
                    zone_id=r.zone_id,
                    line_id=r.line_id,
                    object_class=r.object_class,
                    direction=r.direction,
                    geometry_revision=r.geometry_revision,
                    bucket=r.bucket,
                    bucket_start=r.bucket_start,
                    value=0.0,
                    count=0,
                    sum_value=0.0,
                    updated_at=now,
                )
                session.add(row)
                rows[key] = row
            row.value = float(row.value or 0.0) + d.value
            row.count = int(row.count or 0) + d.count
            row.sum_value = float(row.sum_value or 0.0) + d.sum_value
            if d.min_value is not None and (row.min_value is None or d.min_value < row.min_value):
                row.min_value = d.min_value
            if d.max_value is not None and (row.max_value is None or d.max_value > row.max_value):
                row.max_value = d.max_value
                row.peak_at = d.peak_at
            row.updated_at = now

    async def _flush_states(
        self, session: AsyncSession, ctx: MetricsContext, states: dict[str, OccupancyState]
    ) -> None:
        for key, st in states.items():
            row = await session.get(MetricState, key)
            parts = key.split("|")
            camera_id = parts[3] if len(parts) > 3 else None
            zone_id = parts[4] if len(parts) > 4 else None
            if row is None:
                row = MetricState(
                    state_key=key,
                    scope=ctx.scope,
                    analysis_run_id=ctx.analysis_run_id,
                    kind="occupancy",
                    camera_id=camera_id,
                    zone_id=zone_id,
                    value_json=st.to_json(),
                )
                session.add(row)
            else:
                row.value_json = st.to_json()
                row.updated_at = datetime.now(UTC)

    def _parse_iso(self, raw: str | None) -> datetime | None:
        if not raw:
            return None
        try:
            dt = datetime.fromisoformat(raw)
        except ValueError:
            return None
        return _aware(dt)

    async def _close_occupancy_until(
        self,
        session: AsyncSession,
        ctx: MetricsContext,
        camera_id: str,
        zone_id: str,
        st: OccupancyState,
        at: datetime,
        samples: dict[str, _SampleRef],
    ) -> None:
        """Accrue the occupancy that was valid until ``at``. Gaps beyond the heartbeat are downtime."""
        started = self._parse_iso(st.segment_started_at) or self._parse_iso(st.accrued_until)
        if started is None or at <= started:
            return
        gap = (at - started).total_seconds()
        if gap > MAX_OCCUPANCY_GAP_SEC:
            # Do not extend the last known occupancy across a disconnected period.
            st.segment_started_at = None
            st.accrued_until = None
            return
        self._accrue_interval(ctx, camera_id, zone_id, st, started, at, samples)
        session.add(
            MetricOccupancySegment(
                id=f"ocs_{uuid.uuid4().hex[:16]}",
                scope=ctx.scope,
                analysis_run_id=ctx.analysis_run_id,
                camera_id=camera_id,
                zone_id=zone_id,
                geometry_revision=st.geometry_revision,
                started_at=started,
                ended_at=at,
                occupancy=st.current,
                counts_json=st.counts(),
            )
        )

    def _accrue_interval(
        self,
        ctx: MetricsContext,
        camera_id: str,
        zone_id: str,
        st: OccupancyState,
        start: datetime,
        end: datetime,
        samples: dict[str, _SampleRef],
    ) -> None:
        cursor = start
        while cursor < end:
            minute_end = self.bucket_start(cursor, "minute") + timedelta(minutes=1)
            slice_end = min(end, minute_end)
            seconds = (slice_end - cursor).total_seconds()
            if seconds > 0:
                for bucket in BUCKETS:
                    ref = _SampleRef(
                        scope=ctx.scope,
                        analysis_run_id=ctx.analysis_run_id,
                        metric_type=METRIC_OCCUPANCY_INTEGRAL,
                        site_id=ctx.site_id,
                        camera_id=camera_id,
                        zone_id=zone_id,
                        line_id=None,
                        object_class=None,
                        direction=None,
                        geometry_revision=st.geometry_revision,
                        bucket=bucket,
                        bucket_start=self.bucket_start(cursor, bucket),
                    )
                    existing = samples.get(ref.key)
                    if existing is None:
                        samples[ref.key] = ref
                        existing = ref
                    # value = covered seconds, sum_value = occupancy * seconds, max = peak occupancy.
                    existing.delta.value += seconds
                    existing.delta.sum_value += float(st.current) * seconds
                    existing.delta.count += 1
                    if existing.delta.max_value is None or float(st.current) > existing.delta.max_value:
                        existing.delta.max_value = float(st.current)
                        existing.delta.peak_at = cursor
            cursor = slice_end

    async def note_analysis(
        self,
        session: AsyncSession,
        *,
        camera_id: str,
        at: datetime,
        ctx: MetricsContext | None = None,
        available: bool = True,
        reason: str = "analysis",
    ) -> None:
        """Record analysis coverage and advance open occupancy without inventing exits."""
        ctx = ctx or MetricsContext()
        at = _aware(at)
        open_row = (
            await session.execute(
                select(MetricCoverageInterval)
                .where(
                    MetricCoverageInterval.scope == ctx.scope,
                    MetricCoverageInterval.camera_id == camera_id,
                    MetricCoverageInterval.ended_at.is_(None),
                    MetricCoverageInterval.analysis_run_id == ctx.analysis_run_id
                    if ctx.analysis_run_id
                    else MetricCoverageInterval.analysis_run_id.is_(None),
                )
                .order_by(MetricCoverageInterval.started_at.desc())
            )
        ).scalars().first()

        if available:
            if open_row is None:
                session.add(
                    MetricCoverageInterval(
                        id=f"cov_{uuid.uuid4().hex[:16]}",
                        scope=ctx.scope,
                        analysis_run_id=ctx.analysis_run_id,
                        camera_id=camera_id,
                        started_at=at,
                        ended_at=None,
                        last_seen_at=at,
                        reason=reason,
                    )
                )
            else:
                gap = (at - _aware(open_row.last_seen_at)).total_seconds()
                if gap > MAX_OCCUPANCY_GAP_SEC:
                    open_row.ended_at = _aware(open_row.last_seen_at)
                    session.add(
                        MetricCoverageInterval(
                            id=f"cov_{uuid.uuid4().hex[:16]}",
                            scope=ctx.scope,
                            analysis_run_id=ctx.analysis_run_id,
                            camera_id=camera_id,
                            started_at=at,
                            ended_at=None,
                            last_seen_at=at,
                            reason=reason,
                        )
                    )
                else:
                    open_row.last_seen_at = at
            await self._advance_camera_occupancy(session, ctx, camera_id, at)
        elif open_row is not None:
            close_at = at if at >= _aware(open_row.last_seen_at) else _aware(open_row.last_seen_at)
            # Close at last seen when the stop is later than the heartbeat gap.
            if (close_at - _aware(open_row.last_seen_at)).total_seconds() > MAX_OCCUPANCY_GAP_SEC:
                close_at = _aware(open_row.last_seen_at)
            open_row.ended_at = close_at
            open_row.last_seen_at = close_at
            open_row.reason = reason
            await self._advance_camera_occupancy(session, ctx, camera_id, close_at, close=True)

    async def _advance_camera_occupancy(
        self,
        session: AsyncSession,
        ctx: MetricsContext,
        camera_id: str,
        at: datetime,
        *,
        close: bool = False,
    ) -> None:
        rows = (
            await session.execute(
                select(MetricState).where(
                    MetricState.scope == ctx.scope,
                    MetricState.kind == "occupancy",
                    MetricState.camera_id == camera_id,
                    MetricState.analysis_run_id == ctx.analysis_run_id
                    if ctx.analysis_run_id
                    else MetricState.analysis_run_id.is_(None),
                )
            )
        ).scalars().all()
        samples: dict[str, _SampleRef] = {}
        for row in rows:
            st = OccupancyState.from_json(row.value_json)
            zone_id = row.zone_id or ""
            if not zone_id:
                continue
            await self._close_occupancy_until(session, ctx, camera_id, zone_id, st, at, samples)
            if close:
                st.segment_started_at = None
                st.accrued_until = None
            else:
                st.segment_started_at = at.isoformat()
                st.accrued_until = at.isoformat()
                # Analysis resumed. Live occupancy is valid again; it is not rewritten as zero.
                st.valid = True
            row.value_json = st.to_json()
            row.updated_at = datetime.now(UTC)
        await self._flush_samples(session, samples)

    async def close_open_coverage(self, session: AsyncSession) -> int:
        """Service restart: close open intervals at last seen. Do not accrue across the downtime."""
        rows = (
            await session.execute(select(MetricCoverageInterval).where(MetricCoverageInterval.ended_at.is_(None)))
        ).scalars().all()
        closed = 0
        for row in rows:
            row.ended_at = _aware(row.last_seen_at)
            row.reason = "service_restart"
            closed += 1
        states = (await session.execute(select(MetricState).where(MetricState.kind == "occupancy"))).scalars().all()
        for row in states:
            st = OccupancyState.from_json(row.value_json)
            st.segment_started_at = None
            st.accrued_until = None
            # Track ids from before the restart are not live. Keep the last count only as history.
            st.active = {}
            st.entered_at = {}
            st.current = 0
            # Last known occupancy is historical until analysis resumes. Do not present it as live zero.
            st.valid = False
            row.value_json = st.to_json()
        return closed

    # ------------------------------------------------------------------ reads
    async def get_occupancy(
        self, session: AsyncSession, ctx: MetricsContext, camera_id: str, zone_id: str
    ) -> OccupancyState:
        row = await session.get(MetricState, occupancy_state_key(ctx, camera_id, zone_id))
        return OccupancyState.from_json(row.value_json if row else None)
