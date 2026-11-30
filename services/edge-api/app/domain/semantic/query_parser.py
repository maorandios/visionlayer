"""Deterministic Hebrew/English query parsing for hybrid semantic search (no LLM)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# YOLOX PRIMARY_CLASSES (source of truth mirrored for parsing).
SUPPORTED_OBJECT_CLASSES = frozenset(
    {"person", "car", "truck", "bus", "bicycle", "motorcycle"}
)
VEHICLE_CLASSES = frozenset({"car", "truck", "bus", "bicycle", "motorcycle"})

SUPPORTED_COLORS = frozenset(
    {"red", "white", "black", "blue", "green", "yellow", "gray", "orange", "brown"}
)

# Longer phrases first to avoid incorrect substring matches.
_CLASS_PATTERNS: list[tuple[str, frozenset[str] | str]] = [
    (r"\bmotorcycles?\b|\bmotorbikes?\b|\bאופנועים?\b|\bאופנוע\b", "motorcycle"),
    (r"\bbicycles?\b|\bbikes?\b|\bאופניים\b|\bאופניים\b|\bאופניים\b|\bאופני\b", "bicycle"),
    (r"\btrucks?\b|\blorries?\b|\bמשאיות?\b|\bמשאית\b", "truck"),
    (r"\bbuses?\b|\bאוטובוסים?\b|\bאוטובוס\b", "bus"),
    (
        r"\bcars?\b|\bautomobiles?\b|\bמכוניות?\b|\bמכונית\b|\bאוטו\b|\bאוטובוס\b",
        "car",
    ),
    # "אוטו" already covered; avoid matching אוטובוס as car — handled by bus first.
    (r"\bpersons?\b|\bpeople\b|\bpedestrians?\b|\bאנשים\b|\bאדם\b|\bהולכי.?רגל\b", "person"),
    # Vehicle group (Hebrew "רכב" / English vehicles) → all vehicle classes.
    (r"\bvehicles?\b|\bרכב\b|\bרכבים\b", VEHICLE_CLASSES),
]

# Fix car pattern: don't include אוטובוס in car — rewrite car line without bus.
_CLASS_PATTERNS = [
    (r"\bmotorcycles?\b|\bmotorbikes?\b|\bאופנועים?\b|\bאופנוע\b", "motorcycle"),
    (r"\bbicycles?\b|\bbikes?\b|\bאופניים\b", "bicycle"),
    (r"\btrucks?\b|\blorries?\b|\bמשאיות?\b|\bמשאית\b", "truck"),
    (r"\bbuses?\b|\bאוטובוסים?\b|\bאוטובוס\b", "bus"),
    (r"\bcars?\b|\bautomobiles?\b|\bמכוניות?\b|\bמכונית\b|\bאוטו(?!בוס)\b", "car"),
    (r"\bpersons?\b|\bpeople\b|\bpedestrians?\b|\bאנשים\b|\bאדם\b|\bהולכי[\s\-]?רגל\b", "person"),
    (r"\bvehicles?\b|\bרכב\b|\bרכבים\b", VEHICLE_CLASSES),
]

_COLOR_PATTERNS: list[tuple[str, str]] = [
    (r"\bred\b|\bאדומות?\b|\bאדומים?\b|\bאדום\b|\bאדומה\b", "red"),
    (r"\bwhite\b|\bלבנות?\b|\bלבנים?\b|\bלבן\b|\bלבנה\b", "white"),
    (r"\bblack\b|\bשחורות?\b|\bשחורים?\b|\bשחור\b|\bשחורה\b", "black"),
    (r"\bblue\b|\bכחולות?\b|\bכחולים?\b|\bכחול\b|\bכחולה\b", "blue"),
    (r"\bgreen\b|\bירוקות?\b|\bירוקים?\b|\bירוק\b|\bירוקה\b", "green"),
    (r"\byellow\b|\bצהובות?\b|\bצהובים?\b|\bצהוב\b|\bצהובה\b", "yellow"),
    (r"\bgr[ae]y\b|\bאפורות?\b|\bאפורים?\b|\bאפור\b|\bאפורה\b", "gray"),
    (r"\borange\b|\bכתומות?\b|\bכתומים?\b|\bכתום\b|\bכתומה\b", "orange"),
    (r"\bbrown\b|\bחומות?\b|\bחומים?\b|\bחום\b|\bחומה\b", "brown"),
]

_SCENE_HINTS = re.compile(
    r"כביש\s*ריק|empty\s+road|מחסן|warehouse|עצים|trees?|autumn|סצנה|scene|"
    r"intersection|צומת|בניין|building|interior|interior|רצפה",
    re.IGNORECASE,
)


@dataclass(slots=True)
class ParsedQuery:
    original: str
    mode: str  # auto|object|scene (resolved preferred mode for auto)
    object_classes: list[str] = field(default_factory=list)
    color: str | None = None
    object_query_confident: bool = False
    notes_he: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "original": self.original,
            "preferred_mode": self.mode,
            "object_classes": list(self.object_classes),
            "color": self.color,
            "object_query_confident": self.object_query_confident,
            "notes_he": self.notes_he,
        }


def parse_query(text: str, *, forced_mode: str | None = None) -> ParsedQuery:
    raw = (text or "").strip()
    lowered = raw.lower()
    classes: list[str] = []
    for pattern, target in _CLASS_PATTERNS:
        if re.search(pattern, raw, flags=re.IGNORECASE):
            if isinstance(target, frozenset):
                for c in sorted(target):
                    if c not in classes:
                        classes.append(c)
            elif target not in classes:
                classes.append(target)

    color: str | None = None
    for pattern, name in _COLOR_PATTERNS:
        if re.search(pattern, raw, flags=re.IGNORECASE):
            color = name
            break

    mode = (forced_mode or "auto").strip().lower()
    if mode not in {"auto", "object", "scene"}:
        mode = "auto"

    preferred = mode
    confident = bool(classes)
    notes = None
    if mode == "auto":
        if classes:
            preferred = "object"
        elif _SCENE_HINTS.search(raw) or _SCENE_HINTS.search(lowered):
            preferred = "scene"
        else:
            preferred = "scene"
            if color and not classes:
                notes = "זוהה צבע ללא מחלקת אובייקט נתמכת — משתמשים בחיפוש סצנה"
                confident = False

    if classes and any(c not in SUPPORTED_OBJECT_CLASSES for c in classes):
        notes = "חלק מהמחלקות אינן נתמכות בזיהוי הנוכחי"
        classes = [c for c in classes if c in SUPPORTED_OBJECT_CLASSES]
        confident = bool(classes)

    return ParsedQuery(
        original=raw,
        mode=preferred if mode == "auto" else mode,
        object_classes=classes,
        color=color,
        object_query_confident=confident and preferred == "object",
        notes_he=notes,
    )
