"""DeepStreamVisionBackend — replay skeleton (no NVIDIA runtime).

Transports
----------
- ``replay`` (implemented): read DeepStream-like JSONL → mapper → Unified Detection
- ``native`` (not implemented): future Jetson / pyds probe — returns unavailable health

Modes
-----
- **batch** (default): finite fixture, AI Test style — caller finalizes Product pipeline
- **continuous**: async generator of per-frame detections; no end-of-video finalize
  until the consumer stops. Optional timed delay from pts deltas.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from class_mapping import DEEPSTREAM_REPLAY_CLASS_ID_MAP
from detection_contract import validate_detections
from replay.deepstream_jsonl_source import DeepStreamJsonlSource

from .mapper import MapDiagnostics, map_frame_to_detections
from .models import DeepStreamFrameMetadata

logger = logging.getLogger(__name__)

Transport = Literal["replay", "native"]
ReplayPace = Literal["fast", "timed"]


@dataclass
class ReplayDiagnostics:
    backend: str = "deepstream_replay"
    transport: str = "replay"
    fixture_path: str | None = None
    frames_replayed: int = 0
    objects_received: int = 0
    detections_emitted: int = 0
    skipped_unknown_class: int = 0
    skipped_invalid: int = 0
    warnings: list[str] = field(default_factory=list)
    native_runtime_available: bool = False

    def absorb(self, diag: MapDiagnostics) -> None:
        self.objects_received += diag.objects_received
        self.detections_emitted += diag.detections_emitted
        self.skipped_unknown_class += diag.skipped_unknown_class
        self.skipped_invalid += diag.skipped_invalid
        self.warnings.extend(diag.warnings)

    def to_dict(self) -> dict[str, Any]:
        return {
            "backend": self.backend,
            "transport": self.transport,
            "fixture_path": self.fixture_path,
            "frames_replayed": self.frames_replayed,
            "objects_received": self.objects_received,
            "detections_emitted": self.detections_emitted,
            "skipped_unknown_class": self.skipped_unknown_class,
            "skipped_invalid": self.skipped_invalid,
            "warnings": list(self.warnings),
            "native_runtime_available": self.native_runtime_available,
        }


@dataclass
class ReplayBatchResult:
    detections: list[dict[str, Any]]
    diagnostics: ReplayDiagnostics
    frames: list[DeepStreamFrameMetadata]


class DeepStreamVisionBackend:
    """Vision backend skeleton for DeepStream metadata → Unified Detection."""

    def __init__(
        self,
        *,
        transport: Transport = "replay",
        fixture_path: Path | str | None = None,
        class_id_map: Mapping[int, str] | None = None,
        base_unix_ts: float | None = None,
        pace: ReplayPace = "fast",
        camera_id_override: str | None = None,
        clamp_bbox: bool = True,
    ) -> None:
        self.transport = transport
        self.fixture_path = Path(fixture_path) if fixture_path else None
        self.class_id_map = dict(class_id_map) if class_id_map is not None else dict(
            DEEPSTREAM_REPLAY_CLASS_ID_MAP
        )
        self.base_unix_ts = float(base_unix_ts) if base_unix_ts is not None else 1_700_000_000.0
        self.pace = pace
        self.camera_id_override = camera_id_override
        self.clamp_bbox = clamp_bbox
        self.last_diagnostics = ReplayDiagnostics(transport=transport)

    # ------------------------------------------------------------------ health / caps
    def health(self) -> dict[str, Any]:
        if self.transport == "native":
            return {
                "status": "unavailable",
                "backend": "deepstream",
                "runtime": "native",
                "native_runtime_available": False,
                "reason": "native DeepStream runtime not installed",
            }
        return {
            "status": "ready",
            "backend": "deepstream",
            "runtime": "replay",
            "native_runtime_available": False,
            "fixture_configured": self.fixture_path is not None,
            "fixture_exists": bool(self.fixture_path and self.fixture_path.is_file()),
        }

    def capabilities(self) -> dict[str, Any]:
        if self.transport == "native":
            return {
                "backend": "deepstream",
                "transport": "native",
                "supports_file_analysis": False,
                "supports_continuous_stream": False,
                "supports_native_deepstream": False,
                "supports_tracking": False,
                "supports_frame_index": False,
                "implemented": False,
            }
        return {
            "backend": "deepstream",
            "transport": "replay",
            "supports_file_analysis": True,
            "supports_continuous_stream": False,  # simulated continuous only
            "supports_continuous_simulation": True,
            "supports_native_deepstream": False,
            "supports_tracking": True,
            "supports_frame_index": True,
            "supports_timed_replay": True,
            "implemented": True,
        }

    # ------------------------------------------------------------------ mapping helpers
    def _prepare_frame(self, frame: DeepStreamFrameMetadata) -> DeepStreamFrameMetadata:
        if self.camera_id_override:
            frame.camera_id = self.camera_id_override
        return frame

    def map_frames(
        self,
        frames: list[DeepStreamFrameMetadata],
        *,
        diagnostics: ReplayDiagnostics | None = None,
    ) -> list[dict[str, Any]]:
        diag = diagnostics or ReplayDiagnostics(
            transport=self.transport,
            fixture_path=str(self.fixture_path) if self.fixture_path else None,
        )
        detections: list[dict[str, Any]] = []
        for frame in frames:
            frame = self._prepare_frame(frame)
            dets, frame_diag = map_frame_to_detections(
                frame,
                base_unix_ts=self.base_unix_ts,
                class_id_map=self.class_id_map,
                clamp_bbox=self.clamp_bbox,
            )
            diag.frames_replayed += 1
            diag.absorb(frame_diag)
            detections.extend(dets)
        validate_detections(detections)
        self.last_diagnostics = diag
        return detections

    # ------------------------------------------------------------------ batch replay
    def analyze_batch(self, *, validate: bool = True) -> ReplayBatchResult:
        """Finite fast/timed batch — AI Test style. Does not touch Product Logic."""
        if self.transport == "native":
            raise NotImplementedError(
                "native DeepStream transport is not available; use transport='replay'"
            )
        if self.fixture_path is None:
            raise ValueError("fixture_path is required for replay transport")

        source = DeepStreamJsonlSource(self.fixture_path)
        frames = source.load()
        diag = ReplayDiagnostics(
            transport="replay",
            fixture_path=str(self.fixture_path),
        )
        if self.pace == "timed":
            # Batch still returns all detections; timed pacing is for continuous mode.
            logger.debug("timed pace in batch mode has no effect (use stream_continuous)")

        detections = self.map_frames(frames, diagnostics=diag)
        if validate:
            validate_detections(detections)
        return ReplayBatchResult(detections=detections, diagnostics=diag, frames=frames)

    # ------------------------------------------------------------------ continuous simulation
    async def stream_continuous(
        self,
        *,
        pace: ReplayPace | None = None,
        time_scale: float = 1.0,
    ) -> AsyncIterator[list[dict[str, Any]]]:
        """Yield per-frame detection lists like a continuous stream.

        Does **not** signal end-of-video finalize — the consumer decides when to
        stop and whether to call DetectionPipeline with ``finalize=True``.
        """
        if self.transport == "native":
            raise NotImplementedError(
                "native DeepStream transport is not available; use transport='replay'"
            )
        if self.fixture_path is None:
            raise ValueError("fixture_path is required for replay transport")

        pace = pace or self.pace
        source = DeepStreamJsonlSource(self.fixture_path)
        frames = source.load()
        diag = ReplayDiagnostics(
            transport="replay",
            fixture_path=str(self.fixture_path),
        )
        prev_pts: float | None = None
        wall0 = time.monotonic()
        for frame in frames:
            frame = self._prepare_frame(frame)
            dets, frame_diag = map_frame_to_detections(
                frame,
                base_unix_ts=self.base_unix_ts,
                class_id_map=self.class_id_map,
                clamp_bbox=self.clamp_bbox,
            )
            diag.frames_replayed += 1
            diag.absorb(frame_diag)
            validate_detections(dets)

            if pace == "timed" and prev_pts is not None:
                pts = frame.video_timestamp_sec()
                delay = max(0.0, (pts - prev_pts) * time_scale)
                if delay > 0:
                    await asyncio.sleep(delay)
            prev_pts = frame.video_timestamp_sec()
            yield dets

        self.last_diagnostics = diag
        _ = wall0  # reserved for future wall-clock diagnostics
