"""Product-safe access to per-frame YOLOX detection (+ optional video-local tracking)."""

from __future__ import annotations

import sys
import threading
from pathlib import Path
from typing import Any, Sequence

import numpy as np

_tracker_lock = threading.Lock()
_trackers: dict[str, Any] = {}


def _ensure_vision_path() -> Path:
    edge_api = Path(__file__).resolve().parents[3]
    vision_root = edge_api.parent / "vision"
    if str(vision_root) not in sys.path:
        sys.path.insert(0, str(vision_root))
    return vision_root


def detect_objects(
    image_bgr: np.ndarray,
    *,
    execution_provider: str = "auto",
    target_classes: Sequence[str] | None = None,
    model_path: str | None = None,
) -> list[dict[str, Any]]:
    _ensure_vision_path()
    from boundary import detect_objects_in_frame

    return detect_objects_in_frame(
        image_bgr,
        execution_provider=execution_provider,
        target_classes=list(target_classes) if target_classes else None,
        model_path=model_path,
    )


def detect_and_track(
    image_bgr: np.ndarray,
    *,
    scope_id: str,
    frame_rate: float = 1.0,
    execution_provider: str = "auto",
    target_classes: Sequence[str] | None = None,
    model_path: str | None = None,
) -> list[dict[str, Any]]:
    """Detect with shared YOLOX session, then update a video-local ByteTrack session.

    ``track_id`` values are scoped to ``scope_id`` only (asset/job) — not persistent
    identity and not cross-camera.
    """
    _ensure_vision_path()
    from boundary import detect_objects_in_frame
    from lab_api import create_tracker

    from detectors.base import RawDetection

    dets = detect_objects_in_frame(
        image_bgr,
        execution_provider=execution_provider,
        target_classes=list(target_classes) if target_classes else None,
        model_path=model_path,
    )
    h, w = int(image_bgr.shape[0]), int(image_bgr.shape[1])
    raw = [
        RawDetection(
            class_name=str(d.get("class_name") or ""),
            confidence=float(d.get("confidence") or 0.0),
            bbox=(
                float(d["bbox"][0]),
                float(d["bbox"][1]),
                float(d["bbox"][2]),
                float(d["bbox"][3]),
            ),
        )
        for d in dets
        if d.get("bbox") and len(d["bbox"]) == 4
    ]
    with _tracker_lock:
        tracker = _trackers.get(scope_id)
        if tracker is None:
            tracker = create_tracker(kind="bytetrack", frame_rate=max(1.0, float(frame_rate)))
            _trackers[scope_id] = tracker
        try:
            tracks = tracker.update(raw, frame_size=(w, h))
        except Exception:
            return [{**d, "track_id": None} for d in dets]

    out: list[dict[str, Any]] = []
    for t in tracks:
        bbox = t.bbox
        out.append(
            {
                "class_name": str(t.class_name),
                "confidence": float(t.confidence),
                "bbox": [float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])],
                "track_id": int(t.track_id),
            }
        )
    if not out and dets:
        return [{**d, "track_id": None} for d in dets]
    return out


def reset_tracker(scope_id: str | None = None) -> None:
    with _tracker_lock:
        if scope_id is None:
            _trackers.clear()
        else:
            _trackers.pop(scope_id, None)


def detector_info() -> dict[str, Any]:
    _ensure_vision_path()
    from boundary import get_frame_detector_info

    return get_frame_detector_info()


def reset_detector() -> None:
    _ensure_vision_path()
    from boundary import reset_frame_detector

    reset_frame_detector()
