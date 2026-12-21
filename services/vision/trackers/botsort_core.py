"""BoT-SORT association core (clean-room).

Reference: Aharon et al., "BoT-SORT" (arXiv:2206.14651), MIT.
Camera-motion compensation uses sparse optical flow when a frame is provided.
Appearance ReID, when enabled, uses a same-camera HSV histogram of the object
crop. It is not facial recognition and is never used across cameras.
"""

from __future__ import annotations

from collections.abc import Callable

import cv2
import numpy as np

from trackers.assignment import hungarian_assignment
from trackers.bytetrack_core import KalmanFilterXYAH, TrackStats, iou_batch, xyxy_to_xyah
from trackers.candidate_tracks import CandidateTrack
from trackers.config import TrackerConfig


def _crop_hist(frame: np.ndarray, box: np.ndarray) -> np.ndarray | None:
    h, w = frame.shape[:2]
    x1 = int(max(0, min(w - 1, box[0])))
    y1 = int(max(0, min(h - 1, box[1])))
    x2 = int(max(0, min(w, box[2])))
    y2 = int(max(0, min(h, box[3])))
    if x2 - x1 < 4 or y2 - y1 < 4:
        return None
    crop = frame[y1:y2, x1:x2]
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
    cv2.normalize(hist, hist)
    return hist.flatten().astype(np.float32)


def _cosine_distance(a: np.ndarray | None, b: np.ndarray | None) -> float:
    if a is None or b is None:
        return 1.0
    na = float(np.linalg.norm(a))
    nb = float(np.linalg.norm(b))
    if na < 1e-6 or nb < 1e-6:
        return 1.0
    return float(1.0 - np.dot(a, b) / (na * nb))


class BotSortCore:
    def __init__(
        self,
        config: TrackerConfig,
        *,
        frame_rate: float,
        id_factory: Callable[[], int] | None = None,
        use_reid: bool = False,
    ) -> None:
        self.config = config
        self.frame_rate = max(1.0, float(frame_rate))
        self.use_reid = bool(use_reid)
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
        self._prev_gray: np.ndarray | None = None

    def reset(self) -> None:
        self.frame_id = 0
        self._next_id_local = 1
        self.tracked = []
        self.lost = []
        self.stats = TrackStats()
        self._last_timestamp = None
        self._prev_gray = None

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

        warp = self._gmc(frame)
        for t in self.tracked + self.lost:
            t.mean, t.covariance = self.kf.predict(t.mean, t.covariance)
            if warp is not None:
                t.mean = self._apply_warp(t.mean, warp)
            t.age += 1

        appearances = None
        if self.use_reid and frame is not None and dets_high.size:
            appearances = [_crop_hist(frame, box) for box in dets_high]

        track_pool = list(self.tracked) + list(self.lost)
        matches_h, u_tr_h, u_det_h = self._associate(
            track_pool, dets_high, self.config.match_threshold, appearances
        )
        matched_ids: set[int] = set()
        for it, idet in matches_h:
            app = None if appearances is None else appearances[idet]
            self._apply(track_pool[it], dets_high[idet], float(scores_high[idet]), names_high[idet], app)
            matched_ids.add(track_pool[it].track_id)

        rem_tracks = [
            track_pool[i]
            for i in u_tr_h
            if track_pool[i].state == "tracked" and track_pool[i].track_id not in matched_ids
        ]
        matches_l, _a, _b = self._associate(rem_tracks, dets_low, 0.5, None)
        for it, idet in matches_l:
            self._apply(rem_tracks[it], dets_low[idet], float(scores_low[idet]), names_low[idet], None)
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
            app = None if appearances is None else appearances[idet]
            tr = CandidateTrack(
                track_id=tid,
                class_name=names_high[idet],
                mean=mean,
                covariance=cov,
                score=float(scores_high[idet]),
                last_timestamp=self._last_timestamp,
                first_timestamp=self._last_timestamp,
                last_observation=np.asarray(dets_high[idet], dtype=np.float32).copy(),
                appearance=app,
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
        if frame is not None:
            self._prev_gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        return list(self.tracked)

    def _gmc(self, frame: np.ndarray | None) -> np.ndarray | None:
        if frame is None or self._prev_gray is None:
            return None
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        prev_pts = cv2.goodFeaturesToTrack(self._prev_gray, maxCorners=200, qualityLevel=0.01, minDistance=8)
        if prev_pts is None or len(prev_pts) < 8:
            return None
        next_pts, status, _err = cv2.calcOpticalFlowPyrLK(self._prev_gray, gray, prev_pts, None)
        if next_pts is None or status is None:
            return None
        mask = status.reshape(-1) == 1
        if int(mask.sum()) < 8:
            return None
        mat, _inliers = cv2.estimateAffinePartial2D(prev_pts[mask], next_pts[mask], method=cv2.RANSAC)
        return mat

    def _apply_warp(self, mean: np.ndarray, warp: np.ndarray) -> np.ndarray:
        cx, cy = float(mean[0]), float(mean[1])
        mapped = warp @ np.array([cx, cy, 1.0], dtype=np.float32)
        out = mean.copy()
        out[0] = float(mapped[0])
        out[1] = float(mapped[1])
        return out

    def _apply(
        self,
        track: CandidateTrack,
        box: np.ndarray,
        score: float,
        class_name: str,
        appearance: np.ndarray | None,
    ) -> None:
        track.mean, track.covariance = self.kf.update(track.mean, track.covariance, xyxy_to_xyah(box))
        track.score = score
        track.hits += 1
        track.time_since_update = 0
        track.state = "tracked"
        track.frames_seen += 1
        track.last_timestamp = self._last_timestamp
        track.class_name = str(class_name)
        track.last_observation = np.asarray(box, dtype=np.float32).copy()
        if appearance is not None:
            if track.appearance is None:
                track.appearance = appearance
            else:
                track.appearance = 0.9 * track.appearance + 0.1 * appearance

    def _expired(self, track: CandidateTrack) -> bool:
        if track.time_since_update <= 0:
            return False
        if self._last_timestamp is not None and track.last_timestamp is not None and self.lost_seconds > 0:
            return (self._last_timestamp - track.last_timestamp) > self.lost_seconds
        return track.time_since_update > self.buffer_size

    def _associate(
        self,
        tracks: list[CandidateTrack],
        dets: np.ndarray,
        match_thresh: float,
        appearances: list[np.ndarray | None] | None,
    ):
        if not tracks or dets.size == 0:
            return [], list(range(len(tracks))), list(range(0 if dets.size == 0 else len(dets)))
        track_boxes = np.stack([t.tlbr for t in tracks], axis=0)
        iou_cost = 1.0 - iou_batch(track_boxes, dets)
        if self.use_reid and appearances is not None:
            app_cost = np.ones_like(iou_cost)
            for i, t in enumerate(tracks):
                for j, app in enumerate(appearances):
                    app_cost[i, j] = _cosine_distance(t.appearance, app)
            # Fuse appearance only as a same-camera continuity cue.
            cost = np.minimum(iou_cost, 0.5 * iou_cost + 0.5 * app_cost)
            # Reject pairs that are both spatially and visually implausible.
            cost = np.where((iou_cost > 0.8) & (app_cost > 0.5), 1.0, cost)
        else:
            cost = iou_cost
        return hungarian_assignment(cost.astype(np.float32), float(match_thresh))
