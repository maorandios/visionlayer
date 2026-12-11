"""Shared frame analysis packets — one decode + one YOLOX + tracks for multiple consumers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class FrameAnalysisPacket:
    """Authoritative per-frame result for Rules and Semantic consumers."""

    source_id: str
    session_id: str
    frame_id: int
    frame_index: int
    timestamp_sec: float
    width: int
    height: int
    detections: list[dict[str, Any]]
    detector_config_id: str
    image_bgr: Any | None = None  # optional; cleared by producer after consumers finish
    decode_count: int = 1
    yolox_infer_count: int = 1


@dataclass
class SharedPipelineCounters:
    frames_decoded: int = 0
    yolox_inferences: int = 0
    duplicate_yolox_inferences: int = 0
    detector_sessions: int = 0
    tracker_instances: int = 0
    scene_embeddings: int = 0
    object_embeddings: int = 0
    semantic_queue_drops: int = 0
    semantic_coverage_gaps: int = 0
    rules_batches: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "frames_decoded": self.frames_decoded,
            "yolox_inferences": self.yolox_inferences,
            "duplicate_yolox_inferences": self.duplicate_yolox_inferences,
            "detector_sessions": self.detector_sessions,
            "tracker_instances": self.tracker_instances,
            "scene_embeddings": self.scene_embeddings,
            "object_embeddings": self.object_embeddings,
            "semantic_queue_drops": self.semantic_queue_drops,
            "semantic_coverage_gaps": self.semantic_coverage_gaps,
            "rules_batches": self.rules_batches,
        }
