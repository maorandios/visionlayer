"""Pydantic API schemas for Phase 1."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

# --- Auth ---


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserResponse(BaseModel):
    id: str
    username: str
    role: str


# --- Cameras ---


class CameraCreate(BaseModel):
    id: str | None = Field(default=None, min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    location: str | None = Field(default=None, max_length=200)
    enabled: bool = True
    # Live RTSP source (Phase 3.3). Credentials may be embedded in the URL or sent separately;
    # they are stored encrypted and never returned by the API.
    rtsp_url: str | None = Field(default=None, max_length=2048)
    rtsp_username: str | None = Field(default=None, max_length=256)
    rtsp_password: str | None = Field(default=None, max_length=256)
    detection_fps: float | None = Field(default=None, ge=0.5, le=15.0)


class CameraUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    location: str | None = Field(default=None, max_length=200)
    enabled: bool | None = None
    rtsp_url: str | None = Field(default=None, max_length=2048)
    rtsp_username: str | None = Field(default=None, max_length=256)
    rtsp_password: str | None = Field(default=None, max_length=256)
    clear_credentials: bool = False
    detection_fps: float | None = Field(default=None, ge=0.5, le=15.0)


class CameraResponse(BaseModel):
    id: str
    name: str
    location: str | None
    enabled: bool
    status: str
    created_at: datetime
    updated_at: datetime
    # "rtsp" for live network cameras, "video_lab" for uploaded-video cameras (vcam_*), else "other".
    source_type: str = "other"
    # Credential-free, query-masked URL for display only. Raw credentials are never exposed.
    rtsp_url_masked: str | None = None
    has_credentials: bool = False
    detection_fps: float | None = None


# --- Zones ---


class ZoneCreate(BaseModel):
    id: str | None = Field(default=None, min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    kind: Literal["polygon"] = "polygon"
    points: list[list[float]] = Field(min_length=3)
    enabled: bool = True

    @field_validator("points")
    @classmethod
    def validate_points(cls, value: list[list[float]]) -> list[list[float]]:
        for point in value:
            if len(point) != 2:
                raise ValueError("each point must be [x, y]")
            x, y = point
            if not (0.0 <= float(x) <= 1.0 and 0.0 <= float(y) <= 1.0):
                raise ValueError("coordinates must be normalized to 0–1")
        return value


class ZoneUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    points: list[list[float]] | None = None
    enabled: bool | None = None

    @field_validator("points")
    @classmethod
    def validate_points(cls, value: list[list[float]] | None) -> list[list[float]] | None:
        if value is None:
            return value
        for point in value:
            if len(point) != 2:
                raise ValueError("each point must be [x, y]")
            x, y = point
            if not (0.0 <= float(x) <= 1.0 and 0.0 <= float(y) <= 1.0):
                raise ValueError("coordinates must be normalized to 0–1")
        if len(value) < 3:
            raise ValueError("polygon requires at least 3 points")
        return value


class ZoneResponse(BaseModel):
    id: str
    camera_id: str
    name: str
    kind: str
    points: list[list[float]]
    enabled: bool
    created_at: datetime


# --- Rules ---


class ScheduleSchema(BaseModel):
    from_: str = Field(alias="from", pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    to: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    days: list[int] | None = None
    timezone: str | None = None

    model_config = {"populate_by_name": True}


class RuleConditions(BaseModel):
    object_classes: list[str] = Field(default_factory=list)
    object_families: list[Literal["PERSON", "VEHICLE"]] | None = None
    camera_id: str | None = None
    zone_id: str | None = None
    line_id: str | None = None
    direction: Literal["any", "a_to_b", "b_to_a"] | None = "any"
    trigger: (
        Literal[
            "zone_presence",
            "zone_enter",
            "zone_exit",
            "line_cross",
            "dwell",
            "count_threshold",
        ]
        | None
    ) = None
    schedule: ScheduleSchema | None = None
    min_duration_seconds: int = Field(default=0, ge=0)
    count: int | None = Field(default=None, ge=1)
    threshold: float | None = None
    operator: Literal["gte", "gt", "lte", "lt", "eq"] | None = "gte"
    aggregation_window_seconds: int | None = Field(default=None, ge=1)
    aggregation: dict[str, Any] | None = None
    # Wizard "רק לספור": each matching spatial event carries cumulative unique count.
    running_count: bool | None = None
    # Alert severity carried onto RuleMatch / Event (default "warning" when omitted).
    severity: Literal["info", "warning", "critical"] | None = None
    # Wizard metadata only — never affects trigger inference or matching.
    scenario_id: str | None = Field(default=None, max_length=100)
    scenario_options: dict[str, Any] | None = None

    @model_validator(mode="after")
    def require_object_filter(self) -> RuleConditions:
        classes = [c for c in (self.object_classes or []) if str(c).strip()]
        families = list(self.object_families or [])
        if not classes and not families:
            raise ValueError("conditions require object_classes and/or object_families")
        self.object_classes = classes
        return self


class LineCreate(BaseModel):
    id: str | None = Field(default=None, min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    points: list[list[float]] = Field(min_length=2, max_length=2)
    direction: Literal["any", "a_to_b", "b_to_a"] = "any"
    label_a_to_b: str | None = Field(default=None, max_length=100)
    label_b_to_a: str | None = Field(default=None, max_length=100)
    enabled: bool = True

    @field_validator("points")
    @classmethod
    def validate_points(cls, value: list[list[float]]) -> list[list[float]]:
        if len(value) != 2:
            raise ValueError("line requires exactly 2 points")
        for point in value:
            if len(point) != 2:
                raise ValueError("each point must be [x, y]")
            x, y = point
            if not (0.0 <= float(x) <= 1.0 and 0.0 <= float(y) <= 1.0):
                raise ValueError("coordinates must be normalized to 0–1")
        return value


class LineUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    points: list[list[float]] | None = None
    direction: Literal["any", "a_to_b", "b_to_a"] | None = None
    label_a_to_b: str | None = Field(default=None, max_length=100)
    label_b_to_a: str | None = Field(default=None, max_length=100)
    enabled: bool | None = None

    @field_validator("points")
    @classmethod
    def validate_points(cls, value: list[list[float]] | None) -> list[list[float]] | None:
        if value is None:
            return value
        if len(value) != 2:
            raise ValueError("line requires exactly 2 points")
        for point in value:
            if len(point) != 2:
                raise ValueError("each point must be [x, y]")
            x, y = point
            if not (0.0 <= float(x) <= 1.0 and 0.0 <= float(y) <= 1.0):
                raise ValueError("coordinates must be normalized to 0–1")
        return value


class LineResponse(BaseModel):
    id: str
    camera_id: str
    name: str
    points: list[list[float]]
    direction: str
    label_a_to_b: str | None = None
    label_b_to_a: str | None = None
    enabled: bool
    created_at: datetime


# --- Rules ---


class RuleAction(BaseModel):
    type: Literal["push_notification", "create_event"]


class RuleCreate(BaseModel):
    id: str | None = Field(default=None, min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=200)
    enabled: bool = True
    conditions: RuleConditions
    actions: list[RuleAction] = Field(min_length=1)
    cooldown_seconds: int = Field(default=0, ge=0)


class RuleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    enabled: bool | None = None
    conditions: RuleConditions | None = None
    actions: list[RuleAction] | None = None
    cooldown_seconds: int | None = Field(default=None, ge=0)


class RuleResponse(BaseModel):
    id: str
    name: str
    enabled: bool
    conditions: dict[str, Any]
    actions: list[dict[str, Any]]
    cooldown_seconds: int
    last_triggered_at: datetime | None
    created_at: datetime
    updated_at: datetime


class RuleValidateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    enabled: bool = True
    conditions: RuleConditions
    actions: list[RuleAction] = Field(min_length=1)
    cooldown_seconds: int = Field(default=0, ge=0)


class RuleValidateResponse(BaseModel):
    valid: bool
    errors: list[str] = Field(default_factory=list)


# --- Draft rule test mode (isolated; never persists) ---


class RuleTestStartRequest(BaseModel):
    conditions: RuleConditions
    cooldown_seconds: int = Field(default=0, ge=0)
    max_duration_seconds: int | None = Field(default=None, ge=5, le=600)


class RuleTestStartResponse(BaseModel):
    session_id: str
    expires_at: datetime
    # False when no live worker is running for the camera (nothing will be fed to the test).
    camera_live: bool = False


class RuleTestMatch(BaseModel):
    status: Literal["confirmed"] = "confirmed"
    timestamp: datetime
    object_class: str | None = None
    track_id: int | None = None
    spatial_event: str | None = None
    message_he: str | None = None
    evidence: dict[str, Any] = Field(default_factory=dict)


class RuleTestStatusResponse(BaseModel):
    active: bool
    session_id: str | None = None
    started_at: datetime | None = None
    expires_at: datetime | None = None
    matches: list[RuleTestMatch] = Field(default_factory=list)
    match_count: int = 0
    stale_stop_ignored: bool | None = None
    stale_session: bool | None = None
    active_session_id: str | None = None


# --- Events ---


class EventResponse(BaseModel):
    id: str
    camera_id: str
    rule_id: str | None
    type: str
    severity: str
    object_class: str | None
    track_id: int | None
    zone_id: str | None
    confidence: float | None
    started_at: datetime
    ended_at: datetime | None
    state: str
    message_he: str | None
    payload: dict[str, Any]
    created_at: datetime
    media_status: str = "none"
    trigger_timestamp_sec: float | None = None
    source_analysis_run_id: str | None = None
    has_snapshot: bool = False
    has_clip: bool = False
    # Phase 3.3.5D.1
    revision: int = 1
    assigned_user_id: str | None = None
    first_acknowledged_at: datetime | None = None
    first_response_at: datetime | None = None
    resolved_at: datetime | None = None
    resolved_by_user_id: str | None = None
    resolution_disposition: str | None = None
    resolution_reason: str | None = None
    context: dict[str, Any] = Field(default_factory=dict)


class EventAckResponse(BaseModel):
    id: str
    state: str
    revision: int = 1


class EventListResponse(BaseModel):
    items: list[EventResponse]
    next_cursor: str | None = None
    has_more: bool = False


class EventCountsResponse(BaseModel):
    total: int
    by_state: dict[str, int]


class EventActivityResponse(BaseModel):
    id: str
    event_id: str
    actor_user_id: str | None = None
    actor_username: str | None = None
    actor_origin: str = "system"
    action: str
    previous: dict[str, Any] = Field(default_factory=dict)
    new: dict[str, Any] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class EventClaimRequest(BaseModel):
    expected_revision: int | None = None


class EventAssignRequest(BaseModel):
    assignee_user_id: str = Field(min_length=1)
    note: str | None = Field(default=None, max_length=2000)
    expected_revision: int | None = None


class EventNoteRequest(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    expected_revision: int | None = None


class EventResolveRequest(BaseModel):
    disposition: str = Field(min_length=1)
    reason: str | None = Field(default=None, max_length=4000)
    expected_revision: int | None = None


class EventReopenRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=4000)
    expected_revision: int | None = None


class EventReconcileRequest(BaseModel):
    """Client resumes after WS reconnect — returns events newer than cursor."""

    since_created_at: datetime | None = None
    since_id: str | None = None
    known: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Optional [{id, revision}] for stale detection",
    )
    limit: int = Field(default=100, ge=1, le=200)


class EventReconcileResponse(BaseModel):
    events: list[EventResponse]
    stale_ids: list[str] = Field(default_factory=list)
    server_time: datetime


class RuleTestStopRequest(BaseModel):
    """Optional session ownership — stale stops must not kill a newer session."""

    session_id: str | None = None


# --- Simulation ---


class SimulateDetectionRequest(BaseModel):
    camera_id: str
    class_: str = Field(alias="class")
    confidence: float = Field(default=0.95, ge=0, le=1)
    bbox: list[float] = Field(min_length=4, max_length=4)
    track_id: int | None = Field(default=1, ge=0)
    timestamp: float | None = None
    frame_size: list[int] = Field(default_factory=lambda: [1920, 1080])
    source: Literal["mock", "dev", "deepstream", "hailo"] = "mock"

    model_config = {"populate_by_name": True}


class SimulateScenarioRequest(BaseModel):
    scenario: Literal[
        "person_enter_zone",
        "person_loiter_zone",
        "person_leave_zone",
        "truck_enter_zone",
    ]
    camera_id: str
    zone_id: str
    track_id: int = Field(default=42, ge=0)
    base_timestamp: float | None = None
    duration_seconds: float = Field(default=35.0, ge=0)
    frame_size: list[int] = Field(default_factory=lambda: [1920, 1080])


class SimulateResponse(BaseModel):
    detections_published: int
    event_ids: list[str]
