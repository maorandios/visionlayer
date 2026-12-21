"""OC-SORT association core (clean-room).

Reference: Cao et al., "Observation-Centric SORT" (arXiv:2203.14360), MIT.
Uses last observations for association, observation-centric momentum, and
re-update after re-finding a lost track. Family separation stays in the adapter.
"""

from __future__ import annotations

from collections.abc import Callable

import numpy as np

from trackers.assignment import hungarian_assignment
from trackers.bytetrack_core import KalmanFilterXYAH, TrackStats, iou_batch, xyxy_to_xyah
from trackers.candidate_tracks import CandidateTrack
from trackers.config import TrackerConfig


def _center(box: np.ndarray) -> np.ndarray:
    return np.array([(box[0] + box[2]) * 0.5, (box[1] + box[3]) * 0.5], dtype=np.float32)


class OCSortCore:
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
        self.inertia = 0.2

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
            track = track_pool[it]
            was_lost = track.state == "lost"
            self._apply(track, dets_high[idet], float(scores_high[idet]), names_high[idet], reupdate=was_lost)
            matched_ids.add(track.track_id)

        rem_tracks = [
            track_pool[i]
            for i in u_tr_h
            if track_pool[i].state == "tracked" and track_pool[i].track_id not in matched_ids
        ]
        matches_l, _a, _b = self._associate(rem_tracks, dets_low, 0.5)
        for it, idet in matches_l:
            self._apply(rem_tracks[it], dets_low[idet], float(scores_low[idet]), names_low[idet], reupdate=False)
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
            box = dets_high[idet]
            tr = CandidateTrack(
                track_id=tid,
                class_name=names_high[idet],
                mean=mean,
                covariance=cov,
                score=float(scores_high[idet]),
                last_timestamp=self._last_timestamp,
                first_timestamp=self._last_timestamp,
                last_observation=np.asarray(box, dtype=np.float32).copy(),
            )
            self.stats.creations += 1
            self.stats.unique_ids.add(tid)
            track_pool.append(tr)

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

    def _apply(
        self,
        track: CandidateTrack,
        box: np.ndarray,
        score: float,
        class_name: str,
        *,
        reupdate: bool,
    ) -> None:
        box = np.asarray(box, dtype=np.float32)
        if reupdate and track.last_observation is not None:
            # Observation-centric re-update: rebuild the filter from the last
            # observation, then walk linearly to the new observation.
            mean, cov = self.kf.initiate(xyxy_to_xyah(track.last_observation))
            steps = max(1, int(track.time_since_update))
            for s in range(1, steps + 1):
                alpha = s / float(steps)
                interp = (1.0 - alpha) * track.last_observation + alpha * box
                mean, cov = self.kf.predict(mean, cov)
                mean, cov = self.kf.update(mean, cov, xyxy_to_xyah(interp))
            track.mean, track.covariance = mean, cov
        else:
            track.mean, track.covariance = self.kf.update(track.mean, track.covariance, xyxy_to_xyah(box))
        if track.last_observation is not None:
            track.velocity = _center(box) - _center(track.last_observation)
        track.prev_observation = None if track.last_observation is None else track.last_observation.copy()
        track.last_observation = box.copy()
        track.score = score
        track.hits += 1
        track.time_since_update = 0
        track.state = "tracked"
        track.frames_seen += 1
        track.last_timestamp = self._last_timestamp
        track.class_name = str(class_name)

    def _expired(self, track: CandidateTrack) -> bool:
        if track.time_since_update <= 0:
            return False
        if self._last_timestamp is not None and track.last_timestamp is not None and self.lost_seconds > 0:
            return (self._last_timestamp - track.last_timestamp) > self.lost_seconds
        return track.time_since_update > self.buffer_size

    def _associate(self, tracks: list[CandidateTrack], dets: np.ndarray, match_thresh: float):
        if not tracks or dets.size == 0:
            return [], list(range(len(tracks))), list(range(0 if dets.size == 0 else len(dets)))
        # Observation-centric: associate against the last observation when present.
        track_boxes = []
        for t in tracks:
            if t.last_observation is not None:
                track_boxes.append(t.last_observation)
            else:
                track_boxes.append(t.tlbr)
        track_boxes_np = np.stack(track_boxes, axis=0)
        iou_cost = 1.0 - iou_batch(track_boxes_np, dets)
        ocm = np.zeros_like(iou_cost)
        for i, t in enumerate(tracks):
            speed = float(np.linalg.norm(t.velocity))
            if speed < 1e-3 or t.last_observation is None:
                continue
            t_c = _center(t.last_observation)
            for j, det in enumerate(dets):
                delta = _center(det) - t_c
                dn = float(np.linalg.norm(delta))
                if dn < 1e-3:
                    continue
                cos = float(np.dot(t.velocity, delta) / (speed * dn))
                ocm[i, j] = 0.5 * (1.0 - max(-1.0, min(1.0, cos)))
        cost = ((1.0 - self.inertia) * iou_cost + self.inertia * ocm).astype(np.float32)
        return hungarian_assignment(cost, float(match_thresh))
