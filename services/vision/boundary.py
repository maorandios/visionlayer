"""OFFICIAL Vision boundary for the Product Layer (edge-api).

Product code must import vision **only** through this module (or ``lab_api``
re-exports that forward here). Do not import detectors, trackers, ONNX, or
cv2 inference paths from edge-api domain code.

Default development backend: YOLOX ONNX + ByteTrack (encapsulated).
Optional dev/test backend: DeepStream **replay** (JSONL → mapper → Detection).
Native DeepStream / Jetson is not implemented.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Collection
from pathlib import Path
from typing import Any

from detection_contract import (
    ALLOWED_SOURCES,
    CANONICAL_CLASSES,
    DETECTION_SCHEMA_VERSION,
    DetectionContractError,
    build_detection,
    validate_detection,
    validate_detections,
)

# Development backend (YOLOX + ByteTrack) — implementation detail.
from lab_api import run_video_lab_analysis as _dev_analyze
from pipeline.video_analyzer import AnalysisResult
from runtime_config import get_vision_runtime_config, resolve_model_order
from sources.metadata import VideoValidationError, probe_video, validate_upload

BACKEND_DEVELOPMENT = "development"
BACKEND_DEEPSTREAM_REPLAY = "deepstream_replay"
BACKEND_MOCK = "mock"


def get_active_vision_backend() -> str:
    """Return configured Product-facing backend name (default: development)."""
    raw = (os.getenv("VISION_BACKEND") or BACKEND_DEVELOPMENT).strip().lower()
    if raw in {"deepstream", "deepstream_replay", "ds_replay"}:
        return BACKEND_DEEPSTREAM_REPLAY
    if raw in {"mock", "fake"}:
        return BACKEND_MOCK
    return BACKEND_DEVELOPMENT


def vision_capabilities() -> dict[str, Any]:
    """Advertise what the active vision stack can do (no hardware SDKs)."""
    active = get_active_vision_backend()
    return {
        "schema_version": "1.0",
        "boundary": "services.vision.boundary",
        "active_backend": active,
        "backends": {
            "development": {
                "implemented": True,
                "detector": "yolox_onnx",
                "tracker": "bytetrack",
                "modes": ["uploaded_video"],
            },
            "deepstream": {
                "implemented": True,  # replay transport only
                "native_implemented": False,
                "modes": ["jsonl_replay"],
                "notes": (
                    "Replay maps DeepStream-like JSONL to Unified Detection. "
                    "Native Jetson/DeepStream runtime is not available."
                ),
            },
            "deepstream_replay": {
                "implemented": True,
                "modes": ["jsonl_replay", "continuous_simulation"],
            },
            "hailo": {
                "implemented": False,
                "modes": ["rtsp"],
            },
            "mock": {
                "implemented": True,
                "modes": ["synthetic"],
            },
        },
        "supported_classes": sorted(CANONICAL_CLASSES),
        "detection_schema_version": DETECTION_SCHEMA_VERSION,
        "allowed_sources": sorted(ALLOWED_SOURCES),
        "continuous_stream": False,
        "notes": (
            "Default AI Test uses analyze_uploaded_video() (YOLOX+ByteTrack). "
            "Set VISION_BACKEND=deepstream_replay + VISION_DEEPSTREAM_FIXTURE for "
            "JSONL replay. Continuous RTSP / native DeepStream are future work."
        ),
    }


def vision_health() -> dict[str, Any]:
    """Health + inference-provider diagnostics (does not prove GPU until a model loads)."""
    from execution_providers import describe_inference_runtime

    active = get_active_vision_backend()
    runtime = get_vision_runtime_config()
    inference = describe_inference_runtime()
    base = {
        "healthy": True,
        "boundary": "services.vision.boundary",
        "active_backend": active,
        "continuous_stream": False,
        "runtime": runtime.to_dict() if hasattr(runtime, "to_dict") else {},
        "inference": inference,
    }
    if active == BACKEND_DEEPSTREAM_REPLAY:
        from adapters.deepstream.backend import DeepStreamVisionBackend

        fixture = os.getenv("VISION_DEEPSTREAM_FIXTURE") or None
        ds = DeepStreamVisionBackend(transport="replay", fixture_path=fixture)
        base["deepstream"] = ds.health()
        base["message"] = "deepstream_replay available (no NVIDIA runtime)"
        return base
    if inference.get("cuda_ep_listed"):
        base["message"] = (
            "development backend available; CUDA EP listed — "
            "confirm using_cuda after model load"
        )
    else:
        base["message"] = (
            "development backend available via analyze_uploaded_video (CPU ORT build "
            "or CUDA EP not listed)"
        )
    return base


def analyze_uploaded_video(
    *,
    video_path: Path | str,
    camera_id: str,
    on_detection: Callable[[dict[str, Any]], None] | None = None,
    on_progress: Callable[[int, int, str], None] | None = None,
    on_frame_analysis: Callable[..., None] | None = None,
    shared_counters: Any | None = None,
    prefer_onnx: bool = True,
    model_path: Path | str | None = None,
    base_unix_ts: float | None = None,
    frame_stride: int | None = None,
    target_classes: Collection[str] | None = None,
    conf_threshold: float | None = None,
    score_threshold: float | None = None,
    uniform_threshold: bool = False,
    validate: bool = True,
) -> AnalysisResult:
    """Official finite-video / AI Test analysis entrypoint (YOLOX+ByteTrack).

    Always uses the development backend — DeepStream replay does not replace
    MP4 analysis. Use ``analyze_deepstream_replay`` for JSONL fixtures.
    """
    result = _dev_analyze(
        video_path=video_path,
        camera_id=camera_id,
        on_detection=on_detection,
        on_progress=on_progress,
        on_frame_analysis=on_frame_analysis,
        shared_counters=shared_counters,
        prefer_onnx=prefer_onnx,
        model_path=model_path,
        base_unix_ts=base_unix_ts,
        frame_stride=frame_stride,
        target_classes=target_classes,
        conf_threshold=conf_threshold,
        score_threshold=score_threshold,
        uniform_threshold=uniform_threshold,
    )
    if validate and result.detections:
        validate_detections(result.detections)
    return result


def analyze_deepstream_replay(
    *,
    fixture_path: Path | str | None = None,
    camera_id: str | None = None,
    base_unix_ts: float | None = None,
    class_id_map: dict[int, str] | None = None,
    transport: str = "replay",
    validate: bool = True,
) -> dict[str, Any]:
    """Dev/test: DeepStream-like JSONL → Unified Detections.

    Does not require NVIDIA hardware. Returns::

        {"detections": [...], "diagnostics": {...}, "backend": "deepstream_replay"}
    """
    from adapters.deepstream.backend import DeepStreamVisionBackend

    path = fixture_path or os.getenv("VISION_DEEPSTREAM_FIXTURE")
    if not path:
        raise ValueError(
            "fixture_path or VISION_DEEPSTREAM_FIXTURE is required for deepstream_replay"
        )
    backend = DeepStreamVisionBackend(
        transport=transport,  # type: ignore[arg-type]
        fixture_path=path,
        base_unix_ts=base_unix_ts,
        class_id_map=class_id_map,
        camera_id_override=camera_id,
    )
    if transport == "native":
        return {
            "detections": [],
            "diagnostics": backend.health(),
            "backend": "deepstream_native",
            "error": "native DeepStream runtime not installed",
        }
    batch = backend.analyze_batch(validate=validate)
    return {
        "detections": batch.detections,
        "diagnostics": batch.diagnostics.to_dict(),
        "backend": "deepstream_replay",
        "fixture_path": str(Path(path)),
    }


def analyze_detections_batch(
    detections: list[dict[str, Any]],
    *,
    validate: bool = True,
) -> list[dict[str, Any]]:
    """Pass-through for FakeVisionBackend / tests — validates contract only."""
    if validate:
        validate_detections(detections)
    return list(detections)


_frame_detector = None
_frame_detector_key: tuple[Any, ...] | None = None


def detect_objects_in_frame(
    image_bgr: Any,
    *,
    execution_provider: str | None = "auto",
    target_classes: Collection[str] | None = None,
    model_path: Path | str | None = None,
    prefer_onnx: bool = True,
) -> list[dict[str, Any]]:
    """Detect objects on a single BGR frame (original-resolution pixel xyxy).

    Product-safe façade around the development YOLOX detector. Returns::

        [{"class_name": str, "confidence": float, "bbox": [x1, y1, x2, y2]}, ...]
    """
    global _frame_detector, _frame_detector_key
    from lab_api import create_detector

    classes_key = tuple(sorted(str(c) for c in target_classes)) if target_classes else ()
    key = (execution_provider or "auto", classes_key, str(model_path or ""), bool(prefer_onnx))
    if _frame_detector is None or _frame_detector_key != key:
        _frame_detector = create_detector(
            prefer_onnx=prefer_onnx,
            model_path=model_path,
            target_classes=target_classes,
            execution_provider=execution_provider,
        )
        _frame_detector_key = key
    raw = _frame_detector.detect(image_bgr)
    out: list[dict[str, Any]] = []
    for d in raw:
        bbox = getattr(d, "bbox", None)
        if bbox is None or len(bbox) != 4:
            continue
        out.append(
            {
                "class_name": str(getattr(d, "class_name", "")),
                "confidence": float(getattr(d, "confidence", 0.0)),
                "bbox": [float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])],
            }
        )
    return out


def get_frame_detector_info() -> dict[str, Any]:
    """Diagnostics for the cached per-frame detector (if loaded)."""
    if _frame_detector is None:
        return {"status": "not_loaded"}
    info = getattr(_frame_detector, "provider_info", None)
    if callable(info):
        info = info()
    if isinstance(info, dict):
        return {"status": "loaded", **info}
    return {
        "status": "loaded",
        "name": getattr(_frame_detector, "name", type(_frame_detector).__name__),
        "supported_classes": list(getattr(_frame_detector, "supported_classes", ()) or ()),
    }


def reset_frame_detector() -> None:
    global _frame_detector, _frame_detector_key
    _frame_detector = None
    _frame_detector_key = None


__all__ = [
    "ALLOWED_SOURCES",
    "BACKEND_DEEPSTREAM_REPLAY",
    "BACKEND_DEVELOPMENT",
    "BACKEND_MOCK",
    "CANONICAL_CLASSES",
    "AnalysisResult",
    "DetectionContractError",
    "VideoValidationError",
    "analyze_deepstream_replay",
    "analyze_detections_batch",
    "analyze_uploaded_video",
    "build_detection",
    "detect_objects_in_frame",
    "get_active_vision_backend",
    "get_frame_detector_info",
    "get_vision_runtime_config",
    "probe_video",
    "reset_frame_detector",
    "resolve_model_order",
    "validate_detection",
    "validate_detections",
    "validate_upload",
    "vision_capabilities",
    "vision_health",
]
