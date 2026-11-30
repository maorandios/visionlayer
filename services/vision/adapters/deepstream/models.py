"""DeepStream-like metadata DTOs used by the replay backend.

These intentionally cover only fields VisionLayer needs to emit Unified
Detections. They are **not** a full mirror of NvDsFrameMeta / NvDsObjectMeta.

Future native probe (pyds) should fill these DTOs then call ``mapper.py``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class DeepStreamObjectMetadata:
    """Minimal object meta — DeepStream left/top/width/height + tracker id."""

    class_id: int
    confidence: float
    left: float
    top: float
    width: float
    height: float
    object_id: int | None = None
    label: str | None = None

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> DeepStreamObjectMetadata:
        oid = raw.get("object_id", raw.get("tracker_id"))
        if oid is not None:
            try:
                oid_i = int(oid)
                if oid_i < 0:
                    oid_i = None
            except (TypeError, ValueError):
                oid_i = None
        else:
            oid_i = None
        return cls(
            class_id=int(raw["class_id"]),
            confidence=float(raw["confidence"]),
            left=float(raw["left"]),
            top=float(raw["top"]),
            width=float(raw["width"]),
            height=float(raw["height"]),
            object_id=oid_i,
            label=str(raw["label"]) if raw.get("label") is not None else None,
        )


@dataclass(slots=True)
class DeepStreamFrameMetadata:
    """One frame of DeepStream-style metadata (JSONL line or future NvDsFrameMeta)."""

    frame_index: int
    camera_id: str
    frame_width: int
    frame_height: int
    objects: list[DeepStreamObjectMetadata] = field(default_factory=list)
    pts_sec: float | None = None
    pts_ns: int | None = None
    source_id: str | None = None
    source_video_path: str | None = None

    def video_timestamp_sec(self) -> float:
        """Media-relative seconds from pts_sec or pts_ns (never wall clock)."""
        if self.pts_sec is not None:
            return float(self.pts_sec)
        if self.pts_ns is not None:
            return float(self.pts_ns) / 1_000_000_000.0
        # Fallback: treat frame_index as 30fps ordinal — fixtures should set pts.
        return float(self.frame_index) / 30.0

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> DeepStreamFrameMetadata:
        objs_raw = raw.get("objects") or []
        if not isinstance(objs_raw, list):
            raise TypeError("objects must be a list")
        objects = [DeepStreamObjectMetadata.from_dict(o) for o in objs_raw if isinstance(o, dict)]
        cam = str(raw.get("camera_id") or raw.get("source_id") or "").strip()
        if not cam:
            raise ValueError("camera_id / source_id required")
        fw = raw.get("frame_width")
        fh = raw.get("frame_height")
        if fw is None or fh is None:
            raise ValueError("frame_width and frame_height are required")
        pts_sec = raw.get("pts_sec")
        pts_ns = raw.get("pts_ns")
        return cls(
            frame_index=int(raw["frame_index"]),
            camera_id=cam,
            frame_width=int(fw),
            frame_height=int(fh),
            objects=objects,
            pts_sec=float(pts_sec) if pts_sec is not None else None,
            pts_ns=int(pts_ns) if pts_ns is not None else None,
            source_id=str(raw["source_id"]) if raw.get("source_id") is not None else None,
            source_video_path=(
                str(raw["source_video_path"]) if raw.get("source_video_path") else None
            ),
        )
