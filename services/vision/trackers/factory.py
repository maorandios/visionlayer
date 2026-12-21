"""Tracker factory. Production default remains ByteTrack."""

from __future__ import annotations

import os
from typing import Any

from trackers.botsort_core import BotSortCore
from trackers.bytetrack_adapter import ByteTrackAdapter
from trackers.bytetrack_ref_core import ByteTrackRefCore
from trackers.config import DEFAULT_TRACKER_CONFIG, TrackerConfig
from trackers.family_adapter import FamilyTrackerAdapter
from trackers.iou_tracker import IoUTracker
from trackers.ocsort_core import OCSortCore

PRODUCTION_TRACKER = "bytetrack"
CANDIDATE_KINDS = (
    "bytetrack",
    "bytetrack_ref",
    "ocsort",
    "botsort",
    "botsort_reid",
    "iou",
)


def resolve_tracker_kind(kind: str | None = None) -> str:
    raw = (kind or os.environ.get("VL_TRACKER_KIND") or PRODUCTION_TRACKER).strip().lower()
    if raw not in CANDIDATE_KINDS:
        return PRODUCTION_TRACKER
    return raw


def create_tracker(
    *,
    kind: str = "bytetrack",
    frame_rate: float | None = None,
    config: TrackerConfig | None = None,
):
    cfg = config or DEFAULT_TRACKER_CONFIG
    fps = frame_rate if frame_rate and frame_rate > 0 else cfg.default_fps
    resolved = resolve_tracker_kind(kind)
    if resolved == "iou":
        return IoUTracker()
    if resolved == "bytetrack":
        return ByteTrackAdapter(config=cfg, frame_rate=fps)
    if resolved == "bytetrack_ref":
        return FamilyTrackerAdapter(
            name="bytetrack_ref",
            core_factory=ByteTrackRefCore,
            config=cfg,
            frame_rate=fps,
        )
    if resolved == "ocsort":
        return FamilyTrackerAdapter(
            name="ocsort",
            core_factory=OCSortCore,
            config=cfg,
            frame_rate=fps,
        )
    if resolved == "botsort":
        return FamilyTrackerAdapter(
            name="botsort",
            core_factory=BotSortCore,
            config=cfg,
            frame_rate=fps,
            core_kwargs={"use_reid": False},
        )
    if resolved == "botsort_reid":
        return FamilyTrackerAdapter(
            name="botsort_reid",
            core_factory=BotSortCore,
            config=cfg,
            frame_rate=fps,
            core_kwargs={"use_reid": True},
        )
    return ByteTrackAdapter(config=cfg, frame_rate=fps)


def tracker_license_notes() -> dict[str, Any]:
    return {
        "bytetrack": {
            "algorithm": "ByteTrack (Zhang et al., arXiv:2110.06864)",
            "reference_repo": "https://github.com/ifzhang/ByteTrack",
            "license": "MIT (reference); VisionLayer implementation is clean-room NumPy",
            "weights": None,
        },
        "bytetrack_ref": {
            "algorithm": "ByteTrack reference-equivalent association",
            "license": "MIT algorithm; clean-room NumPy implementation",
            "weights": None,
        },
        "ocsort": {
            "algorithm": "OC-SORT (Cao et al., arXiv:2203.14360)",
            "reference_repo": "https://github.com/noahcao/OC_SORT",
            "license": "MIT (reference); VisionLayer implementation is clean-room NumPy",
            "weights": None,
        },
        "botsort": {
            "algorithm": "BoT-SORT without appearance ReID (Aharon et al., arXiv:2206.14651)",
            "reference_repo": "https://github.com/NirAharon/BoT-SORT",
            "license": "MIT (reference); clean-room NumPy/OpenCV implementation",
            "weights": None,
        },
        "botsort_reid": {
            "algorithm": "BoT-SORT with same-camera HSV histogram appearance",
            "license": "MIT algorithm; OpenCV histogram, no third-party ReID weights",
            "weights": "none — no FastReID/OSNet weights were introduced",
            "scope": "temporary continuity within one camera and one object family",
        },
    }
