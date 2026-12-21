"""Development vision backend (YOLOX + ByteTrack) — internal to services/vision.

Product Layer (edge-api) should import ``boundary`` (official Vision façade), not
this module's detector/tracker factories. ``run_video_lab_analysis`` remains as the
development implementation called by ``boundary.analyze_uploaded_video``.

Deprecated for Product: prefer ``from boundary import analyze_uploaded_video``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Collection, Literal

from detectors.yolox_onnx import PRIMARY_CLASSES, ScriptedDetector, YoloxOnnxDetector
from pipeline.video_analyzer import AnalysisResult, analyze_video
from runtime_config import (
    apply_opencv_thread_limit,
    get_vision_runtime_config,
    resolve_model_order,
)
from sources.metadata import VideoValidationError, probe_video, validate_upload
from sources.uploaded_video import UploadedVideoSource
from trackers.config import DEFAULT_TRACKER_CONFIG, TrackerConfig
from trackers.factory import create_tracker as _create_tracker_impl

TrackerKind = Literal["bytetrack", "bytetrack_ref", "ocsort", "botsort", "botsort_reid", "iou"]


def create_detector(
    *,
    prefer_onnx: bool = True,
    model_path: Path | str | None = None,
    target_classes: Collection[str] | None = None,
    conf_threshold: float | None = None,
    score_threshold: float | None = None,
    uniform_threshold: bool = False,
    person_conf: float | None = None,
    execution_provider: str | None = None,
):
    """Build detector: ONNX YOLOX when available, else scripted (tests/dev fallback)."""
    apply_opencv_thread_limit()
    class_filter = None
    if target_classes:
        class_filter = frozenset(str(c) for c in target_classes) & PRIMARY_CLASSES
        if not class_filter:
            class_filter = PRIMARY_CLASSES
    if prefer_onnx:
        try:
            path = Path(model_path) if model_path else None
            kwargs: dict[str, Any] = {"class_filter": class_filter}
            runtime = get_vision_runtime_config()
            # Env VISION_YOLOX_CONF activates a measured override (uniform floor, matches eval).
            rt_conf = runtime.conf_threshold
            conf = conf_threshold if conf_threshold is not None else rt_conf
            score = score_threshold if score_threshold is not None else rt_conf
            if conf is not None:
                kwargs["conf_threshold"] = float(conf)
            if score is not None:
                kwargs["score_threshold"] = float(score)
            if uniform_threshold or (rt_conf is not None and conf_threshold is None):
                kwargs["uniform_threshold"] = True
            pconf = person_conf if person_conf is not None else runtime.person_conf
            if pconf is not None:
                kwargs["person_conf"] = float(pconf)
            if execution_provider is not None:
                kwargs["execution_provider"] = str(execution_provider)
            return YoloxOnnxDetector(path, **kwargs)
        except Exception:
            # Live and lab analysis must not silently replace the selected ONNX
            # detector with the scripted test detector.
            raise
    return ScriptedDetector()


def create_tracker(
    *,
    kind: TrackerKind = "bytetrack",
    frame_rate: float | None = None,
    config: TrackerConfig | None = None,
):
    """Factory: ByteTrack is the production/lab default. Candidates are opt-in."""
    return _create_tracker_impl(kind=kind, frame_rate=frame_rate, config=config)


def run_video_lab_analysis(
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
    tracker_kind: TrackerKind = "bytetrack",
    tracker_config: TrackerConfig | None = None,
    conf_threshold: float | None = None,
    score_threshold: float | None = None,
    uniform_threshold: bool = False,
) -> AnalysisResult:
    apply_opencv_thread_limit()
    runtime = get_vision_runtime_config()
    source = UploadedVideoSource(camera_id=camera_id, path=Path(video_path))
    meta = source.metadata()
    fps = float(meta.fps) if meta.fps and meta.fps > 0 else DEFAULT_TRACKER_CONFIG.default_fps
    stride = max(1, int(frame_stride if frame_stride is not None else runtime.frame_stride))
    # Reuse the process-wide shared YOLOX session when config matches semantic indexing.
    # Explicit conf/score/uniform overrides still create a dedicated detector.
    if (
        conf_threshold is None
        and score_threshold is None
        and not uniform_threshold
        and prefer_onnx
    ):
        from boundary import detect_objects_in_frame, get_frame_detector_info

        # Warm / bind shared cache with default Video Lab settings.
        import numpy as _np

        detect_objects_in_frame(
            _np.zeros((64, 64, 3), dtype=_np.uint8),
            execution_provider=getattr(runtime, "execution_provider", "auto"),
            target_classes=target_classes,
            model_path=model_path,
            prefer_onnx=prefer_onnx,
        )
        info = get_frame_detector_info()
        # Prefer the cached instance via a thin adapter that calls detect_objects_in_frame.
        class _SharedDetectorAdapter:
            name = "yolox_onnx_shared"

            @property
            def supported_classes(self):
                return tuple(info.get("supported_classes") or ())

            def detect(self, image_bgr):
                from detectors.base import RawDetection

                raw = detect_objects_in_frame(
                    image_bgr,
                    execution_provider=getattr(runtime, "execution_provider", "auto"),
                    target_classes=target_classes,
                    model_path=model_path,
                    prefer_onnx=prefer_onnx,
                )
                return [
                    RawDetection(
                        class_name=str(d["class_name"]),
                        confidence=float(d["confidence"]),
                        bbox=(
                            float(d["bbox"][0]),
                            float(d["bbox"][1]),
                            float(d["bbox"][2]),
                            float(d["bbox"][3]),
                        ),
                    )
                    for d in raw
                ]

            def provider_info(self):
                return get_frame_detector_info()

        detector = _SharedDetectorAdapter()
    else:
        detector = create_detector(
            prefer_onnx=prefer_onnx,
            model_path=model_path,
            target_classes=target_classes,
            conf_threshold=conf_threshold,
            score_threshold=score_threshold,
            uniform_threshold=uniform_threshold,
        )
    tracker = create_tracker(
        kind=tracker_kind,
        frame_rate=max(1.0, fps / float(stride)),
        config=tracker_config,
    )
    if shared_counters is not None:
        shared_counters.detector_sessions = 1
        shared_counters.tracker_instances = 1
    return analyze_video(
        source,
        detector,
        tracker=tracker,
        camera_id=camera_id,
        base_unix_ts=base_unix_ts,
        source_label="development_video",
        on_detection=on_detection,
        on_progress=on_progress,
        on_frame_analysis=on_frame_analysis,
        shared_counters=shared_counters,
        frame_stride=stride,
        tracker_config=tracker_config,
    )


def analyze_uploaded_video(**kwargs: Any) -> AnalysisResult:
    """Compatibility alias — delegates to the official Vision boundary."""
    from boundary import analyze_uploaded_video as _official

    return _official(**kwargs)


__all__ = [
    "AnalysisResult",
    "TrackerConfig",
    "VideoValidationError",
    "analyze_uploaded_video",
    "create_detector",
    "create_tracker",
    "get_vision_runtime_config",
    "probe_video",
    "resolve_model_order",
    "run_video_lab_analysis",
    "validate_upload",
]
