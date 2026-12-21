"""Rider / two-wheeler association with explicit uncertainty.

A rider remains a person. Overlap alone is not enough to treat a person as a rider.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

_TWO_WHEEL = frozenset({"motorcycle", "bicycle"})


def _iou(a: list[float], b: list[float]) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    if inter <= 0:
        return 0.0
    aa = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    bb = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    return inter / (aa + bb - inter + 1e-9)


@dataclass(frozen=True, slots=True)
class RiderAssociation:
    person_track_id: int
    two_wheel_track_id: int | None
    associated: bool
    uncertainty: float
    reason: str


def associate_rider(person_bbox: list[float], bike_bbox: list[float]) -> tuple[bool, float, str]:
    iou = _iou(person_bbox, bike_bbox)
    px1, py1, px2, py2 = person_bbox
    bx1, by1, bx2, by2 = bike_bbox
    pcx = 0.5 * (px1 + px2)
    bcx = 0.5 * (bx1 + bx2)
    bw = max(1.0, bx2 - bx1)
    bh = max(1.0, by2 - by1)
    ph = max(1.0, py2 - py1)
    horiz = abs(pcx - bcx) <= 0.28 * bw
    person_above = py1 < by1 + 0.25 * bh
    feet_near_wheels = abs(py2 - by2) <= 0.28 * max(bh, ph)
    sits = py2 >= by1 + 0.45 * bh
    # Overlap alone is insufficient.
    if horiz and person_above and feet_near_wheels and sits and iou >= 0.08:
        uncertainty = max(0.05, 0.35 - 0.25 * min(1.0, iou / 0.35))
        return True, uncertainty, "geometry_and_contact"
    if iou >= 0.12 and not (horiz and feet_near_wheels):
        return False, 0.70, "overlap_without_rider_geometry"
    return False, 0.90, "not_associated"


def associate_riders(detections: list[dict[str, Any]]) -> list[RiderAssociation]:
    bikes: list[tuple[int, list[float]]] = []
    people: list[tuple[int, list[float]]] = []
    for det in detections:
        cls = str(det.get("stabilized_class") or det.get("class") or "")
        tid = det.get("track_id")
        bbox = det.get("bbox")
        if tid is None or not isinstance(bbox, (list, tuple)) or len(bbox) < 4:
            continue
        box = [float(x) for x in bbox[:4]]
        if cls in _TWO_WHEEL:
            bikes.append((int(tid), box))
        elif cls == "person":
            people.append((int(tid), box))
    out: list[RiderAssociation] = []
    for pid, pbox in people:
        best: RiderAssociation | None = None
        for bid, bbox in bikes:
            ok, unc, reason = associate_rider(pbox, bbox)
            cand = RiderAssociation(pid, bid, ok, unc, reason)
            if best is None or (cand.associated and cand.uncertainty < best.uncertainty):
                best = cand
        if best is None:
            out.append(RiderAssociation(pid, None, False, 1.0, "no_two_wheeler"))
        else:
            out.append(best)
    return out


def confirmed_rider_person_ids(detections: list[dict[str, Any]], *, max_uncertainty: float = 0.45) -> set[int]:
    return {
        a.person_track_id
        for a in associate_riders(detections)
        if a.associated and a.uncertainty <= max_uncertainty
    }
