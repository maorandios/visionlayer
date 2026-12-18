"""Pydantic schemas for MetricDefinition CRUD."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

MetricDefType = Literal[
    "entries",
    "exits",
    "line_crossings",
    "occupancy_current",
    "occupancy_peak",
    "dwell_avg",
    "dwell_max",
    "objects_observed",
    "zone_entries",
    "zone_exits",
    "occupancy_avg",
    "occupancy_above",
    "camera_objects_current",
    "dwell_active",
    "dwell_active_over",
    "dwell_completed_over",
    "movement_rate",
    "activity_by_bucket",
    "peak_activity_period",
    "period_comparison",
    "alerts_total",
    "alerts_by_severity",
    "alerts_by_rule",
]
ObjectType = Literal["person", "vehicle", "car", "truck", "bus", "motorcycle", "bicycle", "any"]
ScopeType = Literal["camera", "zone", "line"]
DirectionType = Literal["any", "a_to_b", "b_to_a"]


class MetricDefinitionCreate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    metric_type: MetricDefType
    object_type: ObjectType
    scope_type: ScopeType = "camera"
    zone_id: str | None = None
    line_id: str | None = None
    direction: DirectionType | None = None
    enabled: bool = True
    id: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    display_order: int = 0


class MetricDefinitionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    metric_type: MetricDefType | None = None
    object_type: ObjectType | None = None
    scope_type: ScopeType | None = None
    zone_id: str | None = None
    line_id: str | None = None
    direction: DirectionType | None = None
    enabled: bool | None = None
    params: dict[str, Any] | None = None
    display_order: int | None = None
    # Allow clearing spatial refs explicitly
    clear_zone: bool = False
    clear_line: bool = False


class MetricDefinitionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    camera_id: str
    name: str
    metric_type: str
    object_type: str
    object_classes: list[str]
    scope_type: str
    zone_id: str | None = None
    line_id: str | None = None
    direction: str | None = None
    enabled: bool
    params: dict[str, Any] = Field(default_factory=dict)
    display_order: int = 0
    geometry_revision: int | None = None
    created_at: datetime
    updated_at: datetime
    engine_metric_type: str | None = None
    value_field: str | None = None
