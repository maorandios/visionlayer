"""ByteTrackAdapter — family-aware ByteTrack with detailed-class stabilization.

One ByteTrackerCore per object family (person | vehicle) so car↔truck flicker
keeps a stable track_id. Person and vehicle never share a core (riders stay
distinct). Detailed class is majority-stabilized before product emission.
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any

_HISTORY_LEN = 32

import numpy as np

from detectors.base import RawDetection
from object_taxonomy import family_key, family_of, majority_stabilize
from trackers.base import TrackedDetection
from trackers.bytetrack_core import ByteTrackerCore
from trackers.config import DEFAULT_TRACKER_CONFIG, TrackerConfig

_CLASS_HISTORY = 8
_MIN_CLASS_AGREE = 3


@dataclass
class _ClassState:
    stabilized: str
    votes: deque[str] = field(default_factory=lambda: deque(maxlen=_CLASS_HISTORY))


class ByteTrackAdapter:
    """Default tracker: ByteTrack, one core per object family."""

    def __init__(
        self,
        *,
        config: TrackerConfig | None = None,
        frame_rate: float | None = None,
        class_stabilize_agree: int = _MIN_CLASS_AGREE,
    ) -> None:
        self.config = config or DEFAULT_TRACKER_CONFIG
        self._frame_rate = float(frame_rate) if frame_rate and frame_rate > 0 else self.config.default_fps
        self._by_family: dict[str, ByteTrackerCore] = {}
        self._next_global_id = 1
        self._last_frame_size: tuple[int, int] | None = None
        self._last_timestamp: float | None = None
        self._class_state: dict[int, _ClassState] = {}
        self._history: dict[int, deque[tuple[float, float, float]]] = {}
        self._first_seen: dict[int, float] = {}
        self._class_stabilize_agree = max(1, int(class_stabilize_agree))

    @property
    def name(self) -> str:
        return "bytetrack"

    def reset(self) -> None:
        self._by_family.clear()
        self._next_global_id = 1
        self._last_frame_size = None
        self._last_timestamp = None
        self._class_state.clear()
        self._history.clear()
        self._first_seen.clear()

    def _next_id(self) -> int:
        tid = self._next_global_id
        self._next_global_id += 1
        return tid

    def _core_for(self, fam: str) -> ByteTrackerCore:
        if fam not in self._by_family:
            self._by_family[fam] = ByteTrackerCore(
                self.config,
                frame_rate=self._frame_rate,
                id_factory=self._next_id,
            )
        return self._by_family[fam]

    def _stabilize(self, track_id: int, raw_class: str) -> str:
        state = self._class_state.get(track_id)
        if state is None:
            state = _ClassState(stabilized=raw_class)
            state.votes.append(raw_class)
            self._class_state[track_id] = state
            return raw_class
        state.votes.append(raw_class)
        # History for majority_stabilize: [current_stab, ...votes]
        hist = [state.stabilized, *state.votes]
        stab = majority_stabilize(hist, current=raw_class, min_agree=self._class_stabilize_agree)
        # Only flip when consecutive votes agree
        consecutive = 0
        for v in reversed(state.votes):
            if v == raw_class:
                consecutive += 1
            else:
                break
        if consecutive >= self._class_stabilize_agree:
            state.stabilized = raw_class
            return raw_class
        return state.stabilized

    def update(
        self,
        detections: list[RawDetection],
        *,
        frame_size: tuple[int, int] | None = None,
        timestamp: float | None = None,
        frame: Any | None = None,
    ) -> list[TrackedDetection]:
        _ = frame
        if frame_size is not None:
            self._last_frame_size = (int(frame_size[0]), int(frame_size[1]))
        if timestamp is not None:
            self._last_timestamp = float(timestamp)

        by_fam: dict[str, list[RawDetection]] = defaultdict(list)
        for det in detections:
            by_fam[family_key(det.class_name)].append(det)

        # Advance families with zero dets this frame
        for fam, core in list(self._by_family.items()):
            if fam not in by_fam:
                core.update(
                    np.zeros((0, 4), dtype=np.float32),
                    np.zeros((0,), dtype=np.float32),
                    fam,
                    timestamp=self._last_timestamp,
                )

        out: list[TrackedDetection] = []
        active_ids: set[int] = set()
        for fam, dets in by_fam.items():
            boxes = np.array([d.bbox for d in dets], dtype=np.float32)
            scores = np.array([d.confidence for d in dets], dtype=np.float32)
            names = [d.class_name for d in dets]
            core = self._core_for(fam)
            tracks = core.update(boxes, scores, names, timestamp=self._last_timestamp)
            for tr in tracks:
                # Only emit tracks that received an observation this frame.
                if tr.time_since_update != 0:
                    continue
                tlbr = tr.tlbr
                raw = str(tr.class_name)
                stab = self._stabilize(int(tr.track_id), raw)
                fam_name = family_of(stab) or family_of(raw)
                tid = int(tr.track_id)
                active_ids.add(tid)
                ts = float(self._last_timestamp or 0.0)
                cx = 0.5 * (float(tlbr[0]) + float(tlbr[2]))
                cy = float(tlbr[3])
                hist = self._history.setdefault(tid, deque(maxlen=_HISTORY_LEN))
                hist.append((ts, cx, cy))
                if tid not in self._first_seen:
                    self._first_seen[tid] = ts
                out.append(
                    TrackedDetection(
                        class_name=stab,
                        confidence=float(tr.score),
                        bbox=(float(tlbr[0]), float(tlbr[1]), float(tlbr[2]), float(tlbr[3])),
                        track_id=tid,
                        raw_class=raw,
                        stabilized_class=stab,
                        object_family=fam_name,
                        tracking_state=str(tr.state),
                        observed=True,
                        first_seen_timestamp=self._first_seen[tid],
                        last_observed_timestamp=ts,
                        observation_age=int(tr.age),
                        is_observed=True,
                        is_predicted=False,
                        trajectory_history=tuple(hist),
                    )
                )

        # Drop class state for expired tracks
        for tid in list(self._class_state.keys()):
            if tid not in active_ids:
                still_alive = False
                for core in self._by_family.values():
                    if any(t.track_id == tid for t in core.tracked + core.lost):
                        still_alive = True
                        break
                if not still_alive:
                    self._class_state.pop(tid, None)
                    self._history.pop(tid, None)
                    self._first_seen.pop(tid, None)

        return out

    def diagnostics(self) -> dict[str, Any]:
        creations = 0
        losses = 0
        lifetimes: list[int] = []
        unique: set[int] = set()
        for core in self._by_family.values():
            creations += core.stats.creations
            losses += core.stats.losses
            lifetimes.extend(core.stats.lifetimes)
            unique |= set(core.stats.unique_ids)
            for t in core.tracked + core.lost:
                unique.add(t.track_id)
                lifetimes.append(max(1, t.frames_seen))
        avg_life = float(sum(lifetimes) / len(lifetimes)) if lifetimes else 0.0
        return {
            "implementation": "bytetrack",
            "license_note": "Clean-room ByteTrack algorithm (paper arXiv:2110.06864); no AGPL deps",
            "frame_rate": self._frame_rate,
            "config": self.config.to_dict(),
            "unique_tracks": len(unique),
            "track_creations": creations,
            "track_losses": losses,
            "average_track_lifetime_frames": round(avg_life, 2),
            "detections_without_stable_track_id": 0,
            "families_tracked": sorted(self._by_family.keys()),
            "classes_tracked": sorted(self._by_family.keys()),  # compat
            "class_stabilize_agree": self._class_stabilize_agree,
        }


# Public alias matching the task naming
ByteTrackTracker = ByteTrackAdapter
