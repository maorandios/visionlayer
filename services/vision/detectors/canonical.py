"""Canonical detector output shared by every VisionLayer detector adapter."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from detectors.base import RawDetection
from detectors.yolox_onnx import PRIMARY_CLASSES

FAMILY = {
    "person": "PERSON",
    "car": "VEHICLE",
    "truck": "VEHICLE",
    "bus": "VEHICLE",
    "motorcycle": "VEHICLE",
    "bicycle": "VEHICLE",
}


@dataclass(frozen=True, slots=True)
class CanonicalDetection:
    bbox: tuple[float, float, float, float]
    bbox_normalized: tuple[float, float, float, float]
    confidence: float
    raw_class: str
    detailed_class: str
    object_family: str
    timestamp: float | None
    frame_seq: int | None
    detector_id: str

    def to_raw(self) -> RawDetection:
        return RawDetection(
            class_name=self.detailed_class,
            confidence=self.confidence,
            bbox=self.bbox,
        )

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def canonicalize(
    detections: list[RawDetection],
    *,
    frame_size: tuple[int, int],
    detector_id: str,
    timestamp: float | None = None,
    frame_seq: int | None = None,
    raw_classes: list[str] | None = None,
) -> list[CanonicalDetection]:
    width, height = frame_size
    out: list[CanonicalDetection] = []
    for i, det in enumerate(detections):
        cls = str(det.class_name)
        if cls not in PRIMARY_CLASSES:
            continue
        x1, y1, x2, y2 = (float(v) for v in det.bbox)
        raw = raw_classes[i] if raw_classes and i < len(raw_classes) else cls
        out.append(
            CanonicalDetection(
                bbox=(x1, y1, x2, y2),
                bbox_normalized=(
                    x1 / max(width, 1),
                    y1 / max(height, 1),
                    x2 / max(width, 1),
                    y2 / max(height, 1),
                ),
                confidence=float(det.confidence),
                raw_class=str(raw),
                detailed_class=cls,
                object_family=FAMILY[cls],
                timestamp=timestamp,
                frame_seq=frame_seq,
                detector_id=detector_id,
            )
        )
    return out
