"""Map COCO / PeopleNet labels onto VisionLayer primary classes."""

from __future__ import annotations

COCO_TO_VL = {
    "person": "person",
    "bicycle": "bicycle",
    "car": "car",
    "motorcycle": "motorcycle",
    "motorbike": "motorcycle",
    "bus": "bus",
    "truck": "truck",
}

PEOPLENET_TO_VL = {
    "person": "person",
}


def map_class(name: str, *, person_only: bool = False) -> str | None:
    key = str(name or "").strip().lower()
    mapped = PEOPLENET_TO_VL.get(key) if person_only else COCO_TO_VL.get(key)
    return mapped
