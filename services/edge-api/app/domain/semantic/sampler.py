"""Sample full frames from an MP4 at a fixed interval for semantic indexing."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import cv2
import numpy as np

from app.domain.semantic import ALLOWED_SAMPLE_INTERVALS_SEC, DEFAULT_SAMPLE_INTERVAL_SEC


@dataclass(frozen=True, slots=True)
class SampledFrame:
    frame_index: int
    timestamp_ms: int
    timestamp_sec: float
    image_bgr: np.ndarray
    width: int
    height: int


def normalize_sample_interval(sec: float | None) -> float:
    value = float(sec) if sec is not None else DEFAULT_SAMPLE_INTERVAL_SEC
    # Snap to nearest allowed interval
    best = min(ALLOWED_SAMPLE_INTERVALS_SEC, key=lambda x: abs(x - value))
    return float(best)


def estimate_sample_count(*, duration_sec: float, fps: float, interval_sec: float) -> int:
    if duration_sec <= 0 or interval_sec <= 0:
        return 0
    # Inclusive of t=0 through last interval still inside duration
    n = int(duration_sec / interval_sec) + 1
    if fps > 0:
        max_frames = max(1, int(duration_sec * fps) + 1)
        return min(n, max_frames)
    return max(1, n)


def iter_sampled_frames(
    video_path: Path | str,
    *,
    interval_sec: float,
    max_frames: int | None = None,
) -> Iterator[SampledFrame]:
    """Yield BGR frames at approximately every ``interval_sec`` of source time.

    Limitation: events shorter than the sampling interval may be missed.
    """
    interval = normalize_sample_interval(interval_sec)
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open video for sampling: {video_path}")
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0) or 25.0
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        duration = (total / fps) if total > 0 and fps > 0 else 0.0
        t = 0.0
        emitted = 0
        while True:
            if max_frames is not None and emitted >= max_frames:
                break
            if duration > 0 and t > duration + 1e-3:
                break
            frame_index = int(round(t * fps))
            if total > 0 and frame_index >= total:
                break
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_index)
            ok, frame = cap.read()
            if not ok or frame is None:
                # Advance and try a few more; stop if we cannot decode.
                t += interval
                if emitted == 0 and t > interval * 3:
                    break
                if emitted > 0 and t > duration + interval:
                    break
                continue
            h, w = frame.shape[:2]
            ts_ms = int(round(t * 1000.0))
            yield SampledFrame(
                frame_index=frame_index,
                timestamp_ms=ts_ms,
                timestamp_sec=float(t),
                image_bgr=frame,
                width=int(w),
                height=int(h),
            )
            emitted += 1
            t += interval
    finally:
        cap.release()


def write_thumbnail(image_bgr: np.ndarray, out_path: Path, *, max_edge: int = 320) -> None:
    h, w = image_bgr.shape[:2]
    scale = min(1.0, float(max_edge) / float(max(h, w, 1)))
    if scale < 1.0:
        image_bgr = cv2.resize(
            image_bgr,
            (max(1, int(w * scale)), max(1, int(h * scale))),
            interpolation=cv2.INTER_AREA,
        )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out_path), image_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
