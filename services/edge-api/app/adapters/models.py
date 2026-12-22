"""SQLAlchemy ORM models for Phase 1 Product Core."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from app.adapters.db import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="admin")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class Camera(Base):
    __tablename__ = "cameras"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="unknown")
    # RTSP/ONVIF fields reserved for Phase 3 — nullable placeholders
    rtsp_url_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    onvif_host: Mapped[str | None] = mapped_column(String(255), nullable=True)
    username_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    password_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    snapshot_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    # Live RTSP analysis rate (frames/s). NULL = default (VL_LIVE_DEFAULT_DETECTION_FPS).
    detection_fps: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    zones: Mapped[list[Zone]] = relationship(back_populates="camera", cascade="all, delete-orphan")


class Zone(Base):
    __tablename__ = "zones"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    camera_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False, default="polygon")
    points_json: Mapped[list[Any]] = mapped_column(JSON, nullable=False)
    direction: Mapped[str | None] = mapped_column(String(32), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )

    camera: Mapped[Camera] = relationship(back_populates="zones")


class Line(Base):
    """Directional line for crossing rules (two normalized endpoints)."""

    __tablename__ = "lines"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    camera_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    points_json: Mapped[list[Any]] = mapped_column(JSON, nullable=False)
    direction: Mapped[str] = mapped_column(String(32), nullable=False, default="any")
    # Human-readable names for the two sides of the line (e.g. "חוץ" / "פנים") so rules can say
    # "בכיוון כניסה" instead of A→B. Optional; purely presentational.
    label_a_to_b: Mapped[str | None] = mapped_column(String(100), nullable=True)
    label_b_to_a: Mapped[str | None] = mapped_column(String(100), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class CounterStateRow(Base):
    """Optional persisted unique-count bucket (in-memory CounterStore is primary)."""

    __tablename__ = "counter_states"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    counter_key: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    camera_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    zone_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    line_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    object_class: Mapped[str | None] = mapped_column(String(64), nullable=True)
    direction: Mapped[str | None] = mapped_column(String(32), nullable=True)
    rule_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    value: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    track_ids_json: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    window_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    threshold_fired: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class MetricSample(Base):
    """Accumulated metric value for one dimension set + time bucket.

    One row per (scope, analysis_run_id, metric_type, dims..., bucket, bucket_start).
    `sample_key` is the deterministic serialization of that tuple (unique).
    """

    __tablename__ = "metric_samples"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    sample_key: Mapped[str] = mapped_column(String(400), nullable=False, unique=True)
    scope: Mapped[str] = mapped_column(String(32), nullable=False, default="production", index=True)
    analysis_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    metric_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    site_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    camera_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    zone_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    line_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    object_class: Mapped[str | None] = mapped_column(String(64), nullable=True)
    direction: Mapped[str | None] = mapped_column(String(32), nullable=True)
    geometry_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    bucket: Mapped[str] = mapped_column(String(16), nullable=False)  # minute | hour | day | week | month
    bucket_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    value: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sum_value: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    min_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    peak_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class MetricLedger(Base):
    """Idempotency ledger: one row per applied (source occurrence × metric)."""

    __tablename__ = "metric_ledger"

    source_key: Mapped[str] = mapped_column(String(400), primary_key=True)
    scope: Mapped[str] = mapped_column(String(32), nullable=False, default="production")
    analysis_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MetricState(Base):
    """Live (non-bucketed) state such as current zone occupancy."""

    __tablename__ = "metric_state"

    state_key: Mapped[str] = mapped_column(String(400), primary_key=True)
    scope: Mapped[str] = mapped_column(String(32), nullable=False, default="production", index=True)
    analysis_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    camera_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    zone_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    value_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class MetricDefinition(Base):
    """User-configured continuous measurement for a camera (not an Event / Rule).

    Separate from metric_samples — definitions say *what* to surface; samples hold values.
    """

    __tablename__ = "metric_definitions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    camera_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    metric_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    object_type: Mapped[str] = mapped_column(String(64), nullable=False)
    object_classes_json: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    scope_type: Mapped[str] = mapped_column(String(32), nullable=False, default="camera")
    zone_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    line_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    direction: Mapped[str | None] = mapped_column(String(32), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    geometry_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    params_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class GeometryRevision(Base):
    """Immutable snapshot of a zone or line at one revision. Historical metrics point here."""

    __tablename__ = "geometry_revisions"
    __table_args__ = (UniqueConstraint("geometry_kind", "geometry_id", "revision", name="uq_geometry_revision"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    geometry_kind: Mapped[str] = mapped_column(String(16), nullable=False, index=True)  # zone | line
    geometry_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    camera_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    points_json: Mapped[list[Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class MetricOccupancySegment(Base):
    """Closed occupancy interval. Average occupancy is duration-weighted from these rows."""

    __tablename__ = "metric_occupancy_segments"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope: Mapped[str] = mapped_column(String(32), nullable=False, default="production", index=True)
    analysis_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    camera_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    zone_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    geometry_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    ended_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    occupancy: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    counts_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)


class MetricCoverageInterval(Base):
    """Actual analysis availability. Configured camera.enabled is not coverage."""

    __tablename__ = "metric_coverage_intervals"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    scope: Mapped[str] = mapped_column(String(32), nullable=False, default="production", index=True)
    analysis_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    camera_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reason: Mapped[str] = mapped_column(String(64), nullable=False, default="analysis")


class MetricDwellSession(Base):
    """Completed zone stay. Threshold dwell metrics cannot be rebuilt from count/sum/max alone."""

    __tablename__ = "metric_dwell_sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    source_key: Mapped[str] = mapped_column(String(400), nullable=False, unique=True)
    scope: Mapped[str] = mapped_column(String(32), nullable=False, default="production", index=True)
    analysis_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    camera_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    zone_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    object_class: Mapped[str] = mapped_column(String(64), nullable=False)
    geometry_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    duration_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    completed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class MetricDisplayPref(Base):
    """Per-user presentation preferences. Separate from metric definitions and samples."""

    __tablename__ = "metric_display_prefs"
    __table_args__ = (
        UniqueConstraint("user_id", "camera_id", "metric_definition_id", name="uq_metric_display_pref"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    camera_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    metric_definition_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    window_id: Mapped[str] = mapped_column(String(32), nullable=False, default="last_15m")
    visible_on_canvas: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    display_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    chart_type: Mapped[str] = mapped_column(String(32), nullable=False, default="kpi")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Rule(Base):
    __tablename__ = "rules"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    conditions_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    actions_json: Mapped[list[Any]] = mapped_column(JSON, nullable=False)
    cooldown_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skill_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_triggered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Event(Base):
    __tablename__ = "events"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    camera_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    rule_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    skill_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    type: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(32), nullable=False, default="warning")
    object_class: Mapped[str | None] = mapped_column(String(64), nullable=True)
    track_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    zone_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    state: Mapped[str] = mapped_column(String(32), nullable=False, default="new")
    thumbnail_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    snapshot_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    clip_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    media_status: Mapped[str] = mapped_column(String(32), nullable=False, default="none")
    trigger_timestamp_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    source_analysis_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    message_he: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    # Phase 3.3.5D.1 — lifecycle / assignment / historical freeze
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    assigned_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    first_acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    first_response_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    resolution_disposition: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resolution_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    context_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class EventEvidence(Base):
    """Clip lifecycle and immutable evidence snapshot for one event."""

    __tablename__ = "event_evidence"

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    camera_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending", index=True)
    clip_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    snapshot_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    original_snapshot_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    requested_pre_sec: Mapped[float] = mapped_column(Float, nullable=False, default=10.0)
    requested_post_sec: Mapped[float] = mapped_column(Float, nullable=False, default=15.0)
    available_pre_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    available_post_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    clip_start_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    clip_end_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    file_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    codec: Mapped[str | None] = mapped_column(String(64), nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    context_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class EventActivity(Base):
    """Append-only operator/system activity log for a security event."""

    __tablename__ = "event_activities"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    event_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    actor_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    actor_username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    actor_origin: Mapped[str] = mapped_column(String(32), nullable=False, default="system")
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    new_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class VideoLabAsset(Base):
    """Uploaded development video treated as a virtual camera source."""

    __tablename__ = "video_lab_assets"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    camera_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("cameras.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name_he: Mapped[str] = mapped_column(String(200), nullable=False)
    location: Mapped[str | None] = mapped_column(String(200), nullable=True)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    stored_path: Mapped[str] = mapped_column(String(500), nullable=False)
    preview_frame_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    duration_sec: Mapped[float] = mapped_column(Float, nullable=False)
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    fps: Mapped[float] = mapped_column(Float, nullable=False)
    codec: Mapped[str] = mapped_column(String(64), nullable=False, default="unknown")
    frame_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class VideoLabJob(Base):
    __tablename__ = "video_lab_jobs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    asset_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("video_lab_assets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="queued")
    error_he: Mapped[str | None] = mapped_column(Text, nullable=True)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    summary_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    overlays_json: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    timeline_json: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    event_ids_json: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class VideoAnalysisRun(Base):
    """Persistent Benchmark Run for one Video Lab analysis (never overwritten)."""

    __tablename__ = "video_analysis_runs"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("video_lab_jobs.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    asset_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("video_lab_assets.id", ondelete="CASCADE"), nullable=False, index=True
    )
    camera_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="completed")
    detector_model: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    tracker_name: Mapped[str] = mapped_column(String(64), nullable=False, default="bytetrack")
    frame_stride: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    detector_confidence_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    video_duration_sec: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    source_video_fps: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    video_width: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    video_height: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    video_frames_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    detector_frames_analyzed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    detector_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    detections_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    detections_by_class_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    unique_tracks_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unique_tracks_by_class_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    events_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    events_by_rule_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    events_by_type_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    event_ids_json: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    analysis_time_seconds: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    processing_fps: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    track_gallery_json: Mapped[list[Any]] = mapped_column(JSON, nullable=False, default=list)
    analyzed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class VideoAnalysisTrackReview(Base):
    """Manual review of a unique track within a Benchmark Run."""

    __tablename__ = "video_analysis_track_reviews"

    run_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("video_analysis_runs.id", ondelete="CASCADE"), primary_key=True
    )
    track_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    review_status: Mapped[str] = mapped_column(String(32), nullable=False, default="unreviewed")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Setting(Base):
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value_json: Mapped[Any] = mapped_column(JSON, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class AuditLog(Base):
    __tablename__ = "audit_log"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    actor: Mapped[str | None] = mapped_column(String(128), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    payload_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class SemanticIndexState(Base):
    """Persistent per-asset semantic index status (survives process restart)."""

    __tablename__ = "semantic_index_states"

    asset_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("video_lab_assets.id", ondelete="CASCADE"),
        primary_key=True,
    )
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="not_indexed")
    sample_interval_sec: Mapped[float | None] = mapped_column(Float, nullable=True)
    execution_provider: Mapped[str | None] = mapped_column(String(32), nullable=True)
    effective_provider: Mapped[str | None] = mapped_column(String(64), nullable=True)
    model_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    model_revision: Mapped[str | None] = mapped_column(String(64), nullable=True)
    index_config_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    indexed_frames: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    indexed_objects: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    index_mode: Mapped[str | None] = mapped_column(String(32), nullable=True)
    object_counts_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    has_scene_index: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    has_object_index: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_job_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_he: Mapped[str | None] = mapped_column(Text, nullable=True)
    indexed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
