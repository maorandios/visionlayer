"""Edge-api object taxonomy — mirrors services/vision/object_taxonomy.py.

Kept as a local module so edge-api tests do not require importing the vision
package path. Keep definitions in sync when changing families/classes.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Literal

ObjectFamily = Literal["PERSON", "VEHICLE"]

PERSON_CLASSES: frozenset[str] = frozenset({"person"})
VEHICLE_CLASSES: frozenset[str] = frozenset({"car", "truck", "bus", "motorcycle", "bicycle"})
DETAILED_CLASSES: frozenset[str] = PERSON_CLASSES | VEHICLE_CLASSES

FAMILY_TO_CLASSES: dict[str, frozenset[str]] = {
    "PERSON": PERSON_CLASSES,
    "VEHICLE": VEHICLE_CLASSES,
}

CLASS_TO_FAMILY: dict[str, ObjectFamily] = {
    **{c: "PERSON" for c in PERSON_CLASSES},
    **{c: "VEHICLE" for c in VEHICLE_CLASSES},
}


def family_of(class_name: str | None) -> ObjectFamily | None:
    if not class_name:
        return None
    return CLASS_TO_FAMILY.get(str(class_name).strip().lower())


def normalize_family_token(token: str) -> ObjectFamily | None:
    t = str(token).strip().upper()
    if t in FAMILY_TO_CLASSES:
        return t  # type: ignore[return-value]
    return None


def expand_object_filter(
    *,
    object_classes: Sequence[str] | None = None,
    object_families: Sequence[str] | None = None,
) -> frozenset[str] | None:
    allowed: set[str] = set()
    for raw in object_classes or ():
        token = str(raw).strip()
        if not token:
            continue
        fam = normalize_family_token(token)
        if fam is not None:
            allowed |= set(FAMILY_TO_CLASSES[fam])
        else:
            allowed.add(token.lower())
    for raw in object_families or ():
        fam = normalize_family_token(str(raw))
        if fam is not None:
            allowed |= set(FAMILY_TO_CLASSES[fam])
    if not allowed and not (object_classes or object_families):
        return None
    return frozenset(allowed)


def class_matches_filter(
    class_name: str,
    *,
    object_classes: Sequence[str] | None = None,
    object_families: Sequence[str] | None = None,
) -> bool:
    allowed = expand_object_filter(object_classes=object_classes, object_families=object_families)
    if allowed is None:
        return True
    return str(class_name).strip().lower() in allowed


def majority_stabilize(
    history: Iterable[str],
    *,
    current: str,
    min_agree: int = 3,
) -> str:
    hist = [str(x) for x in history]
    if not hist:
        return current
    agree = 0
    cand = hist[-1]
    for c in reversed(hist):
        if c == cand:
            agree += 1
        else:
            break
    if agree >= min_agree:
        return cand
    return hist[0] if hist else current
