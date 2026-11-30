"""Map DeepStream-like object metadata → VisionLayer Unified Detection.

Bbox conversion
---------------
DeepStream: left, top, width, height  →  VisionLayer: [x1, y1, x2, y2]
  x1 = left
  y1 = top
  x2 = left + width
  y2 = top + height

Coordinate space
----------------
Output bbox must be in **full original camera frame** pixels.
Future native DeepStream must undo streammux scale / letterbox / pad **before**
calling this mapper. Replay fixtures already use full-frame coordinates.

Out-of-bounds policy
--------------------
Slight floating overflow past frame edges is **clamped**. Negative or zero size,
missing frame dimensions, or confidence outside [0, 1] → object skipped
(diagnostic), not mapped to a fake class.

Track IDs
---------
``object_id`` / tracker_id → ``track_id`` (integer). Invalid / missing → None.
NvDCF IDs are scoped to the current stream/session — not persistent identity.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from class_mapping import DEEPSTREAM_REPLAY_CLASS_ID_MAP, map_native_class_id, map_native_class_name
from detection_contract import DetectionContractError, build_detection

from .models import DeepStreamFrameMetadata, DeepStreamObjectMetadata

logger = logging.getLogger(__name__)

DETECTION_SOURCE = "deepstream"


@dataclass
class MapDiagnostics:
    objects_received: int = 0
    detections_emitted: int = 0
    skipped_unknown_class: int = 0
    skipped_invalid: int = 0
    warnings: list[str] = field(default_factory=list)

    def merge(self, other: MapDiagnostics) -> None:
        self.objects_received += other.objects_received
        self.detections_emitted += other.detections_emitted
        self.skipped_unknown_class += other.skipped_unknown_class
        self.skipped_invalid += other.skipped_invalid
        self.warnings.extend(other.warnings)

    def to_dict(self) -> dict[str, Any]:
        return {
            "objects_received": self.objects_received,
            "detections_emitted": self.detections_emitted,
            "skipped_unknown_class": self.skipped_unknown_class,
            "skipped_invalid": self.skipped_invalid,
            "warnings": list(self.warnings),
        }


def ltrb_from_ltwh(
    left: float,
    top: float,
    width: float,
    height: float,
) -> tuple[float, float, float, float] | None:
    """Convert DeepStream LTWH → VisionLayer [x1,y1,x2,y2]. None if invalid size."""
    if width <= 0 or height <= 0:
        return None
    x1 = float(left)
    y1 = float(top)
    x2 = x1 + float(width)
    y2 = y1 + float(height)
    if x2 <= x1 or y2 <= y1:
        return None
    return x1, y1, x2, y2


def clamp_bbox_to_frame(
    bbox: tuple[float, float, float, float],
    frame_width: int,
    frame_height: int,
) -> tuple[float, float, float, float] | None:
    """Clamp bbox into [0,W]×[0,H]. Reject if empty after clamp."""
    x1, y1, x2, y2 = bbox
    w, h = float(frame_width), float(frame_height)
    x1 = max(0.0, min(x1, w))
    x2 = max(0.0, min(x2, w))
    y1 = max(0.0, min(y1, h))
    y2 = max(0.0, min(y2, h))
    if x2 <= x1 or y2 <= y1:
        return None
    return x1, y1, x2, y2


def resolve_canonical_class(
    obj: DeepStreamObjectMetadata,
    class_id_map: Mapping[int, str],
) -> str | None:
    """Native class_id (and optional label) → VisionLayer canonical name."""
    mapped = map_native_class_id(obj.class_id, class_id_map)
    if mapped is not None:
        return mapped
    if obj.label:
        return map_native_class_name(obj.label)
    return None


def map_deepstream_object_to_detection(
    obj: DeepStreamObjectMetadata,
    *,
    frame: DeepStreamFrameMetadata,
    base_unix_ts: float,
    class_id_map: Mapping[int, str] | None = None,
    clamp_bbox: bool = True,
) -> tuple[dict[str, Any] | None, str | None]:
    """Map one object. Returns (detection | None, skip_reason | None)."""
    id_map = class_id_map if class_id_map is not None else DEEPSTREAM_REPLAY_CLASS_ID_MAP

    if frame.frame_width < 1 or frame.frame_height < 1:
        return None, "missing_or_invalid_frame_dimensions"
    if frame.frame_index < 0:
        return None, "invalid_frame_index"
    if obj.confidence < 0.0 or obj.confidence > 1.0:
        return None, "confidence_out_of_range"

    canonical = resolve_canonical_class(obj, id_map)
    if canonical is None:
        return None, "unknown_class"

    box = ltrb_from_ltwh(obj.left, obj.top, obj.width, obj.height)
    if box is None:
        return None, "invalid_bbox_size"
    if clamp_bbox:
        clamped = clamp_bbox_to_frame(box, frame.frame_width, frame.frame_height)
        if clamped is None:
            return None, "bbox_outside_frame"
        box = clamped

    video_t = frame.video_timestamp_sec()
    if video_t < 0:
        return None, "invalid_pts"

    track_id = obj.object_id  # already sanitized in DTO (None if invalid)

    try:
        det = build_detection(
            camera_id=frame.camera_id,
            class_name=canonical,
            confidence=obj.confidence,
            bbox=box,
            timestamp=float(base_unix_ts) + video_t,
            source=DETECTION_SOURCE,
            track_id=track_id,
            frame_size=(frame.frame_width, frame.frame_height),
            frame_index=frame.frame_index,
            video_timestamp_sec=video_t,
        )
    except (DetectionContractError, ValueError, TypeError) as exc:
        return None, f"contract:{exc}"
    return det, None


def map_frame_to_detections(
    frame: DeepStreamFrameMetadata,
    *,
    base_unix_ts: float,
    class_id_map: Mapping[int, str] | None = None,
    clamp_bbox: bool = True,
) -> tuple[list[dict[str, Any]], MapDiagnostics]:
    """Map all objects in a frame; skip bad objects without aborting the frame."""
    diag = MapDiagnostics()
    out: list[dict[str, Any]] = []
    for obj in frame.objects:
        diag.objects_received += 1
        det, reason = map_deepstream_object_to_detection(
            obj,
            frame=frame,
            base_unix_ts=base_unix_ts,
            class_id_map=class_id_map,
            clamp_bbox=clamp_bbox,
        )
        if det is None:
            if reason == "unknown_class":
                diag.skipped_unknown_class += 1
                msg = f"frame={frame.frame_index} unknown class_id={obj.class_id}"
                diag.warnings.append(msg)
                logger.debug("deepstream mapper skip: %s", msg)
            else:
                diag.skipped_invalid += 1
                msg = f"frame={frame.frame_index} skip={reason}"
                diag.warnings.append(msg)
                logger.debug("deepstream mapper skip: %s", msg)
            continue
        out.append(det)
        diag.detections_emitted += 1
    return out, diag
