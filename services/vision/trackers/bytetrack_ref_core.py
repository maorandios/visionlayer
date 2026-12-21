"""Reference-equivalent ByteTrack association.

Uses Hungarian assignment, BYTE high/low stages, and lost-track pooling.
Does not apply VisionLayer's greedy matcher, center-distance gate, or unique
lost-track recovery. Family separation and class stabilization remain in the
adapter so the product contract is unchanged.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

from trackers.assignment import hungarian_assignment
from trackers.bytetrack_core import KalmanFilterXYAH, TrackStats, iou_batch, xyxy_to_xyah
from trackers.candidate_tracks import CandidateTrack
from trackers.config import TrackerConfig


class ByteTrackRefCore:
    def __init__(
        self,
        config: TrackerConfig,
        *,
        frame_rate: float,
        id_factory: Callable[[], int] | None = None,
    ) -> None:
        self.config = config
        self.frame_rate = max(1.0, float(frame_rate))
        self.buffer_size = max(1, int(self.frame_rate / 30.0 * config.lost_track_buffer))
        self.max_time_lost = self.buffer_size
        if config.lost_track_seconds is not None and config.lost_track_seconds > 0:
            self.lost_seconds = float(config.lost_track_seconds)
        else:
            self.lost_seconds = float(config.lost_track_buffer) / 30.0
        self._last_timestamp: float | None = None
        self.frame_id = 0
        self._next_id_local = 1
        self._id_factory = id_factory
        self.tracked: list[CandidateTrack] = []
        self.lost: list[CandidateTrack] = []
        self.kf = KalmanFilterXYAH()
        self.stats = TrackStats()

    def reset(self) -> None:
        self.frame_id = 0
        self._next_id_local = 1
        self.tracked = []
        self.lost = []
        self.stats = TrackStats()
        self._last_timestamp = None

    def _alloc_id(self) -> int:
        if self._id_factory is not None:
            return int(self._id_factory())
        tid = self._next_id_local
        self._next_id_local += 1
        return tid

    def update(
        self,
        boxes_xyxy: np.ndarray,
        scores: np.ndarray,
        class_name: str | list[str] | tuple[str, ...] = "object",
        timestamp: float | None = None,
        frame: np.ndarray | None = None,
    ) -> list[CandidateTrack]:
        _ = frame
        self.frame_id += 1
        if timestamp is not None:
            self._last_timestamp = float(timestamp)
        if boxes_xyxy.size == 0:
            boxes_xyxy = np.zeros((0, 4), dtype=np.float32)
            scores = np.zeros((0,), dtype=np.float32)
        n = int(boxes_xyxy.shape[0])
        names = [class_name] * n if isinstance(class_name, str) else [str(c) for c in class_name]
        high_mask = scores > self.config.track_activation_threshold
        low_mask = (scores > self.config.min_confidence) & (~high_mask)
        dets_high, scores_high = boxes_xyxy[high_mask], scores[high_mask]
        names_high = [names[i] for i, m in enumerate(high_mask) if m]
        dets_low, scores_low = boxes_xyxy[low_mask], scores[low_mask]
        names_low = [names[i] for i, m in enumerate(low_mask) if m]

        for t in self.tracked + self.lost:
            t.mean, t.covariance = self.kf.predict(t.mean, t.covariance)
            t.age += 1

        track_pool = list(self.tracked) + list(self.lost)
        matches_h, u_tr_h, u_det_h = self._associate(track_pool, dets_high, self.config.match_threshold)
        matched_ids: set[int] = set()
        for it, idet in matches_h:
            self._apply(track_pool[it], dets_high[idet], float(scores_high[idet]), names_high[idet])
            matched_ids.add(track_pool[it].track_id)

        rem_tracks = [
            track_pool[i]
            for i in u_tr_h
            if track_pool[i].state == "tracked" and track_pool[i].track_id not in matched_ids
        ]
        matches_l, _u_tr_l, _u_det_l = self._associate(rem_tracks, dets_low, 0.5)
        for it, idet in matches_l:
            self._apply(rem_tracks[it], dets_low[idet], float(scores_low[idet]), names_low[idet])
            matched_ids.add(rem_tracks[it].track_id)

        for track in track_pool:
            if track.track_id in matched_ids:
                continue
            track.time_since_update += 1
            if track.state == "tracked":
                track.state = "lost"
                self.stats.losses += 1

        for idet in u_det_h:
            mean, cov = self.kf.initiate(xyxy_to_xyah(dets_high[idet]))
            tid = self._alloc_id()
            tr = CandidateTrack(
                track_id=tid,
                class_name=names_high[idet],
                mean=mean,
                covariance=cov,
                score=float(scores_high[idet]),
                last_timestamp=self._last_timestamp,
                first_timestamp=self._last_timestamp,
                last_observation=dets_high[idet].copy(),
            )
            self.stats.creations += 1
            self.stats.unique_ids.add(tid)
            track_pool.append(tr)
            matched_ids.add(tid)

        new_tracked: list[CandidateTrack] = []
        new_lost: list[CandidateTrack] = []
        for track in track_pool:
            if self._expired(track):
                self.stats.lifetimes.append(max(1, self.frame_id - track.start_frame + 1))
                continue
            if track.state == "tracked":
                new_tracked.append(track)
            elif track.state == "lost":
                new_lost.append(track)
            self.stats.unique_ids.add(track.track_id)
        self.tracked = new_tracked
        self.lost = new_lost
        return list(self.tracked)

    def _apply(self, track: CandidateTrack, box: np.ndarray, score: float, class_name: str) -> None:
        mean, cov = self.kf.update(track.mean, track.covariance, xyxy_to_xyah(box))
        track.mean = mean
        track.covariance = cov
        track.score = score
        track.hits += 1
        track.time_since_update = 0
        track.state = "tracked"
        track.frames_seen += 1
        track.last_timestamp = self._last_timestamp
        track.class_name = str(class_name)
        track.prev_observation = None if track.last_observation is None else track.last_observation.copy()
        track.last_observation = np.asarray(box, dtype=np.float32).copy()

    def _expired(self, track: CandidateTrack) -> bool:
        if track.time_since_update <= 0:
            return False
        if self._last_timestamp is not None and track.last_timestamp is not None and self.lost_seconds > 0:
            return (self._last_timestamp - track.last_timestamp) > self.lost_seconds
        return track.time_since_update > self.max_time_lost

    def _associate(self, tracks: list[CandidateTrack], dets: np.ndarray, match_thresh: float):
        if not tracks or dets.size == 0:
            return [], list(range(len(tracks))), list(range(0 if dets.size == 0 else len(dets)))
        track_boxes = np.stack([t.tlbr for t in tracks], axis=0)
        cost = (1.0 - iou_batch(track_boxes, dets)).astype(np.float32)
        return hungarian_assignment(cost, float(match_thresh))
