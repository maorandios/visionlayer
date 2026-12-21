"""Per-frame live processing: shared YOLOX session -> ByteTrack -> Unified Detection dicts.

Reuses the *existing* detector/tracker/contract components (no second YOLOX or tracking
implementation). Stateful per live camera: owns one tracker. Timestamps:

* ``timestamp`` (event wall clock) = ``packet.wall_time_unix`` (monotonic-anchored, never decreases)
* tracker timestamp = ``packet.timestamp_sec`` (monotonic since source start)
* ``video_timestamp_sec`` is intentionally omitted: a live stream has no media timeline.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from detection_contract import build_detection
from detectors.base import RawDetection
from pipeline.shared_frame import SharedPipelineCounters
from runtime_config import get_vision_runtime_config
from sources.rtsp_live import LiveFrame

SOURCE_LABEL = "rtsp"


@dataclass
class LiveFrameResult:
    seq: int
    epoch: int
    width: int
    height: int
    wall_time_unix: float
    detections: list[dict[str, Any]] = field(default_factory=list)
    boxes: list[dict[str, Any]] = field(default_factory=list)  # overlay-friendly (pixel xyxy)
    infer_ms: float = 0.0
    track_ms: float = 0.0
    preprocess_ms: float = 0.0
    gpu_infer_ms: float = 0.0
    postprocess_ms: float = 0.0


class LiveFrameProcessor:
    def __init__(
        self,
        camera_id: str,
        *,
        detection_fps: float = 5.0,
        execution_provider: str | None = None,
        counters: SharedPipelineCounters | None = None,
    ) -> None:
        from lab_api import create_tracker

        self._create_tracker = create_tracker
        self.camera_id = camera_id
        self._fps = max(1.0, float(detection_fps))
        self._runtime = get_vision_runtime_config()
        self._provider = execution_provider or getattr(self._runtime, "execution_provider", "auto")
        self.counters = counters or SharedPipelineCounters()
        self.counters.detector_sessions = 1
        self.counters.tracker_instances = 1
        # Align ByteTrack high-score activation with detector floors so person_conf /
        # VISION_YOLOX_CONF are not silently ignored for new-track creation (default 0.5).
        self._tracker_config = self._tracker_config_for_runtime(self._runtime)
        # Production default remains ByteTrack unless VL_TRACKER_KIND is set.
        # The running operational process is not restarted onto a candidate.
        from trackers.factory import resolve_tracker_kind

        self._tracker_kind = resolve_tracker_kind(None)
        self._tracker = create_tracker(
            kind=self._tracker_kind, frame_rate=self._fps, config=self._tracker_config
        )
        self._last_seq: int | None = None
        self._infer_ms_total = 0.0
        self._infer_frames = 0

    @staticmethod
    def _tracker_config_for_runtime(runtime) -> "TrackerConfig":
        from trackers.config import DEFAULT_TRACKER_CONFIG, TrackerConfig

        floors: list[float] = []
        if getattr(runtime, "person_conf", None) is not None:
            floors.append(float(runtime.person_conf))
        if getattr(runtime, "conf_threshold", None) is not None:
            floors.append(float(runtime.conf_threshold))
        activation = min(floors) if floors else DEFAULT_TRACKER_CONFIG.track_activation_threshold
        # Keep activation at/below detector floors; never raise above the stock default.
        activation = min(float(activation), float(DEFAULT_TRACKER_CONFIG.track_activation_threshold))
        return TrackerConfig(
            track_activation_threshold=activation,
            min_confidence=min(DEFAULT_TRACKER_CONFIG.min_confidence, activation),
            match_threshold=DEFAULT_TRACKER_CONFIG.match_threshold,
            lost_track_buffer=DEFAULT_TRACKER_CONFIG.lost_track_buffer,
            lost_track_seconds=DEFAULT_TRACKER_CONFIG.lost_track_seconds,
            recover_lost_tracks=DEFAULT_TRACKER_CONFIG.recover_lost_tracks,
            min_hits_to_activate=DEFAULT_TRACKER_CONFIG.min_hits_to_activate,
            default_fps=DEFAULT_TRACKER_CONFIG.default_fps,
        )

    def _make_tracker(self):
        return self._create_tracker(
            kind=getattr(self, "_tracker_kind", "bytetrack"),
            frame_rate=self._fps,
            config=self._tracker_config,
        )

    # -- lifecycle -------------------------------------------------------------------
    def warm(self) -> None:
        """Load the shared YOLOX session (and bind it to this provider) before frames arrive."""
        import numpy as np
        from boundary import detect_objects_in_frame

        detect_objects_in_frame(np.zeros((64, 64, 3), dtype=np.uint8), execution_provider=self._provider)

    def reset(self) -> None:
        """Drop transient tracker state (connection interruption / config change)."""
        self._tracker = self._make_tracker()
        self._last_seq = None

    def set_detection_fps(self, fps: float) -> None:
        fps = max(1.0, float(fps))
        if abs(fps - self._fps) > 0.5:
            self._fps = fps
            self._tracker = self._make_tracker()

    # -- per frame -------------------------------------------------------------------
    def process(self, frame: LiveFrame) -> LiveFrameResult:
        from boundary import detect_objects_in_frame

        pkt = frame.packet
        self.counters.frames_decoded += 1
        if self._last_seq is not None and frame.seq == self._last_seq:
            self.counters.duplicate_yolox_inferences += 1
        self._last_seq = frame.seq

        t0 = time.perf_counter()
        dets = detect_objects_in_frame(pkt.image_bgr, execution_provider=self._provider)
        infer_ms = (time.perf_counter() - t0) * 1000.0
        preprocess_ms = 0.0
        gpu_infer_ms = 0.0
        postprocess_ms = 0.0
        try:
            from boundary import get_last_detect_stages, get_last_forward_passes

            n_fwd = max(1, int(get_last_forward_passes()))
            stages = get_last_detect_stages()
            preprocess_ms = float(stages.get("preprocess") or 0.0)
            gpu_infer_ms = float(stages.get("gpu_infer") or 0.0)
            postprocess_ms = float(stages.get("postprocess") or 0.0)
        except Exception:
            n_fwd = 1
        self.counters.yolox_inferences += n_fwd
        self._infer_ms_total += infer_ms
        self._infer_frames += 1

        raw = [
            RawDetection(
                class_name=str(d["class_name"]),
                confidence=float(d["confidence"]),
                bbox=(float(d["bbox"][0]), float(d["bbox"][1]), float(d["bbox"][2]), float(d["bbox"][3])),
            )
            for d in dets
        ]
        t1 = time.perf_counter()
        tracked = self._tracker.update(
            raw,
            frame_size=(int(pkt.width), int(pkt.height)),
            timestamp=float(pkt.timestamp_sec),
            frame=pkt.image_bgr,
        )
        track_ms = (time.perf_counter() - t1) * 1000.0

        wall = float(pkt.wall_time_unix if pkt.wall_time_unix is not None else time.time())
        out = LiveFrameResult(
            seq=frame.seq,
            epoch=frame.epoch,
            width=int(pkt.width),
            height=int(pkt.height),
            wall_time_unix=wall,
            infer_ms=infer_ms,
            track_ms=track_ms,
            preprocess_ms=preprocess_ms,
            gpu_infer_ms=gpu_infer_ms,
            postprocess_ms=postprocess_ms,
        )
        for tr in tracked:
            bbox = [float(x) for x in tr.bbox]
            stab = getattr(tr, "stabilized_class", None) or tr.class_name
            raw = getattr(tr, "raw_class", None) or tr.class_name
            fam = getattr(tr, "object_family", None)
            out.detections.append(
                build_detection(
                    camera_id=self.camera_id,
                    class_name=stab,
                    confidence=round(float(tr.confidence), 4),
                    bbox=bbox,
                    timestamp=wall,
                    source=SOURCE_LABEL,
                    track_id=int(tr.track_id),
                    frame_size=(int(pkt.width), int(pkt.height)),
                    frame_index=int(pkt.frame_index),
                    object_family=fam,
                    raw_class=raw,
                    stabilized_class=stab,
                    tracking_state=getattr(tr, "tracking_state", None) or "tracked",
                    observed=bool(getattr(tr, "observed", True)),
                )
            )
            out.boxes.append(
                {
                    "track_id": int(tr.track_id),
                    "class": stab,
                    "raw_class": raw,
                    "object_family": fam,
                    "confidence": round(float(tr.confidence), 3),
                    "bbox": bbox,
                }
            )
        return out

    @property
    def mean_infer_ms(self) -> float:
        # Wall-clock per analyzed frame (tiled modes may use multiple forwards).
        n = max(1, self._infer_frames)
        return self._infer_ms_total / n

    @staticmethod
    def provider_info() -> dict[str, Any]:
        from boundary import get_frame_detector_info

        return get_frame_detector_info()
