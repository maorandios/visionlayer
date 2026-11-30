"""Product-safe access to per-frame YOLOX detection via vision boundary."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Sequence

import numpy as np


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


def detector_info() -> dict[str, Any]:
    _ensure_vision_path()
    from boundary import get_frame_detector_info

    return get_frame_detector_info()


def reset_detector() -> None:
    _ensure_vision_path()
    from boundary import reset_frame_detector

    reset_frame_detector()
