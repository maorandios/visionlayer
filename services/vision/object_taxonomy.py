"""Object family / detailed-class taxonomy for VisionLayer.

Families are additive filters for rules, metrics, spatial engines and search.
Detailed classes remain the detector/product contract; existing car-only rules
must never expand to all vehicles unless the rule explicitly lists VEHICLE or
all vehicle classes.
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


def family_key(class_name: str) -> str:
    """Tracker bucket key — person and vehicle families stay separate."""
    fam = family_of(class_name)
    if fam == "PERSON":
        return "person"
    if fam == "VEHICLE":
        return "vehicle"
    return str(class_name).strip().lower()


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
    """Resolve allowed detailed classes from class and/or family filters.

    Deterministic precedence (Phase 3.3.5C):

    - Empty / missing filters -> None (match all).
    - If ``object_classes`` has at least one non-blank token, ONLY those classes
      are matched (exact detailed-class filtering). ``object_families`` is
      ignored for expansion, so ``["car"]`` + ``["VEHICLE"]`` stays car-only.
      A family token placed inside ``object_classes`` (e.g. ``"VEHICLE"``) is an
      explicit request and still expands to its detailed classes.
    - Otherwise ``object_families`` expands to the family's detailed classes.
    - Detailed classes never expand to their family implicitly.
    """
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
    if allowed:
        return frozenset(allowed)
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
    """True if detailed class passes the rule/metric filter.

    Legacy rules with object_classes=["car"] continue to match only car —
    VEHICLE family is never implied.
    """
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
    """Return stabilized class: flip only after min_agree consecutive votes."""
    hist = [str(x) for x in history]
    if not hist:
        return current
    # Consecutive agreement from the end
    agree = 0
    cand = hist[-1]
    for c in reversed(hist):
        if c == cand:
            agree += 1
        else:
            break
    if agree >= min_agree:
        return cand
    # Prefer previous stabilized (first of history if used as [stab]+votes)
    return hist[0] if hist else current
