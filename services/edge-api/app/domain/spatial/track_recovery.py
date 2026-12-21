"""Conservative recovery of recently fragmented ByteTrack identities.

Recovery is one-to-one. Ambiguous candidates are recorded and not merged.
Crossing history is never transferred unless identity continuity is unique.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from math import hypot

from app.domain.vision_taxonomy import family_of


@dataclass
class LostTrack:
    track_id: int
    family: str | None
    object_class: str
    bbox: tuple[float, float, float, float]
    point: tuple[float, float]
    velocity: tuple[float, float]
    timestamp: float
    camera_id: str


@dataclass
class RecoveryDecision:
    original_track_id: int
    recovered_track_id: int
    accepted: bool
    reason: str
    score: float = 0.0


@dataclass
class TrackRecoveryEngine:
    max_gap_sec: float = 1.6
    max_distance: float = 0.08
    _active: dict[tuple[str, int], LostTrack] = field(default_factory=dict)
    _lost: dict[tuple[str, int], LostTrack] = field(default_factory=dict)
    _alias: dict[tuple[str, int], int] = field(default_factory=dict)
    uncertain: list[RecoveryDecision] = field(default_factory=list)
    accepted_recoveries: list[RecoveryDecision] = field(default_factory=list)
    incorrect_merge_guards: int = 0

    def canonical_id(self, camera_id: str, track_id: int) -> int:
        return int(self._alias.get((camera_id, int(track_id)), int(track_id)))

    def observe_batch(
        self,
        *,
        camera_id: str,
        timestamp: float,
        detections: list[dict],
    ) -> list[dict]:
        seen: set[int] = set()
        out: list[dict] = []
        pending_new: list[dict] = []
        for det in detections:
            raw_id = int(det["track_id"])
            canon = self.canonical_id(camera_id, raw_id)
            if (camera_id, raw_id) in self._alias or (camera_id, canon) in self._active:
                remapped = dict(det)
                remapped["track_id"] = canon
                remapped["recovered_from"] = raw_id if canon != raw_id else None
                out.append(remapped)
                seen.add(canon)
                self._remember(camera_id, canon, remapped, timestamp)
            else:
                pending_new.append(det)

        lost_ids = [
            tid
            for (cam, tid), lost in self._lost.items()
            if cam == camera_id and (timestamp - lost.timestamp) <= self.max_gap_sec
        ]
        used_lost: set[int] = set()
        used_new: set[int] = set()
        candidates: list[tuple[float, int, int]] = []
        for det in pending_new:
            nid = int(det["track_id"])
            for lid in lost_ids:
                score = self._score(self._lost[(camera_id, lid)], det, timestamp)
                if score is None:
                    continue
                candidates.append((score, nid, lid))
        candidates.sort(reverse=True)
        new_hits: dict[int, list[int]] = {}
        lost_hits: dict[int, list[int]] = {}
        for score, nid, lid in candidates:
            new_hits.setdefault(nid, []).append(lid)
            lost_hits.setdefault(lid, []).append(nid)

        for score, nid, lid in candidates:
            if nid in used_new or lid in used_lost:
                continue
            if len(new_hits.get(nid, [])) != 1 or len(lost_hits.get(lid, [])) != 1:
                self.uncertain.append(
                    RecoveryDecision(nid, lid, False, "ambiguous_identity", score)
                )
                self.incorrect_merge_guards += 1
                continue
            self._alias[(camera_id, nid)] = lid
            used_new.add(nid)
            used_lost.add(lid)
            self.accepted_recoveries.append(RecoveryDecision(nid, lid, True, "unique_continuity", score))
            det = next(d for d in pending_new if int(d["track_id"]) == nid)
            remapped = dict(det)
            remapped["track_id"] = lid
            remapped["recovered_from"] = nid
            out.append(remapped)
            seen.add(lid)
            self._remember(camera_id, lid, remapped, timestamp)
            self._lost.pop((camera_id, lid), None)

        for det in pending_new:
            nid = int(det["track_id"])
            if nid in used_new:
                continue
            out.append(det)
            seen.add(nid)
            self._remember(camera_id, nid, det, timestamp)

        for key, active in list(self._active.items()):
            if key[0] != camera_id:
                continue
            if key[1] not in seen:
                self._lost[key] = active
                self._active.pop(key, None)
        # Expire old lost tracks.
        for key, lost in list(self._lost.items()):
            if key[0] == camera_id and (timestamp - lost.timestamp) > self.max_gap_sec:
                self._lost.pop(key, None)
        return out

    def _remember(self, camera_id: str, track_id: int, det: dict, timestamp: float) -> None:
        bbox = tuple(float(x) for x in det["bbox"][:4])
        point = det.get("ground_contact") or (
            ((bbox[0] + bbox[2]) * 0.5),
            bbox[3],
        )
        prev = self._active.get((camera_id, track_id))
        vel = (0.0, 0.0)
        if prev is not None:
            dt = max(1e-3, timestamp - prev.timestamp)
            vel = ((point[0] - prev.point[0]) / dt, (point[1] - prev.point[1]) / dt)
        cls = str(det.get("stabilized_class") or det.get("class") or "")
        self._active[(camera_id, track_id)] = LostTrack(
            track_id=track_id,
            family=family_of(cls),
            object_class=cls,
            bbox=bbox,  # type: ignore[arg-type]
            point=(float(point[0]), float(point[1])),
            velocity=vel,
            timestamp=float(timestamp),
            camera_id=camera_id,
        )

    def _score(self, lost: LostTrack, det: dict, timestamp: float) -> float | None:
        cls = str(det.get("stabilized_class") or det.get("class") or "")
        fam = family_of(cls)
        if lost.family and fam and lost.family != fam:
            return None
        gap = timestamp - lost.timestamp
        if gap <= 0 or gap > self.max_gap_sec:
            return None
        bbox = tuple(float(x) for x in det["bbox"][:4])
        point = (
            (bbox[0] + bbox[2]) * 0.5,
            bbox[3],
        )
        # Normalize roughly if points look like pixels.
        px, py = point
        lx, ly = lost.point
        if max(px, py, lx, ly) > 1.5:
            # Pixel-space fallback using bbox centers already stored similarly.
            dist = hypot(px - lx, py - ly)
            scale = max(8.0, (lost.bbox[2] - lost.bbox[0] + lost.bbox[3] - lost.bbox[1]) * 0.5)
            ndist = dist / scale
        else:
            ndist = hypot(px - lx, py - ly)
        pred = (lost.point[0] + lost.velocity[0] * gap, lost.point[1] + lost.velocity[1] * gap)
        if max(pred[0], pred[1], point[0], point[1]) <= 1.5:
            pdist = hypot(point[0] - pred[0], point[1] - pred[1])
        else:
            pdist = ndist
        if ndist > self.max_distance and pdist > self.max_distance:
            return None
        # Opposite motion: reject.
        if lost.velocity != (0.0, 0.0) and max(abs(lost.velocity[0]), abs(lost.velocity[1])) > 0:
            move = (point[0] - lost.point[0], point[1] - lost.point[1])
            if move[0] * lost.velocity[0] + move[1] * lost.velocity[1] < 0 and ndist > 0.02:
                return None
        lw = max(1.0, lost.bbox[2] - lost.bbox[0])
        lh = max(1.0, lost.bbox[3] - lost.bbox[1])
        nw = max(1.0, bbox[2] - bbox[0])
        nh = max(1.0, bbox[3] - bbox[1])
        size_ratio = min(lw, nw) / max(lw, nw) * min(lh, nh) / max(lh, nh)
        if size_ratio < 0.45:
            return None
        return float(0.55 * (1.0 - min(1.0, ndist / self.max_distance)) + 0.25 * size_ratio + 0.20 * (1.0 - gap / self.max_gap_sec))

    def clear_camera(self, camera_id: str) -> None:
        self._active = {k: v for k, v in self._active.items() if k[0] != camera_id}
        self._lost = {k: v for k, v in self._lost.items() if k[0] != camera_id}
        self._alias = {k: v for k, v in self._alias.items() if k[0] != camera_id}
