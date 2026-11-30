"""DeepStream vision adapter — replay skeleton (no pyds / CUDA / TensorRT).

Public surface for tests and ``boundary.analyze_deepstream_replay``.
"""

from __future__ import annotations

from .backend import DeepStreamVisionBackend, ReplayBatchResult, ReplayDiagnostics
from .mapper import MapDiagnostics, map_deepstream_object_to_detection, map_frame_to_detections
from .models import DeepStreamFrameMetadata, DeepStreamObjectMetadata

__all__ = [
    "DeepStreamFrameMetadata",
    "DeepStreamObjectMetadata",
    "DeepStreamVisionBackend",
    "MapDiagnostics",
    "ReplayBatchResult",
    "ReplayDiagnostics",
    "map_deepstream_object_to_detection",
    "map_frame_to_detections",
]
