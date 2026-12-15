"""Phase 3.3.5A — object taxonomy filters (class vs family)."""

from __future__ import annotations

from app.domain.vision_taxonomy import (
    FAMILY_TO_CLASSES,
    class_matches_filter,
    expand_object_filter,
)


def test_class_matches_filter_car_only_does_not_match_truck() -> None:
    assert class_matches_filter("car", object_classes=["car"]) is True
    assert class_matches_filter("truck", object_classes=["car"]) is False
    assert class_matches_filter("bus", object_classes=["car"]) is False


def test_object_families_vehicle_matches_car_and_truck() -> None:
    assert class_matches_filter("car", object_families=["VEHICLE"]) is True
    assert class_matches_filter("truck", object_families=["VEHICLE"]) is True
    assert class_matches_filter("bus", object_families=["VEHICLE"]) is True
    assert class_matches_filter("motorcycle", object_families=["VEHICLE"]) is True
    assert class_matches_filter("person", object_families=["VEHICLE"]) is False
    expanded = expand_object_filter(object_families=["VEHICLE"])
    assert expanded == FAMILY_TO_CLASSES["VEHICLE"]


def test_person_family_matches_person_only() -> None:
    assert class_matches_filter("person", object_families=["PERSON"]) is True
    assert class_matches_filter("car", object_families=["PERSON"]) is False
    assert class_matches_filter("truck", object_families=["PERSON"]) is False
    expanded = expand_object_filter(object_families=["PERSON"])
    assert expanded == frozenset({"person"})


def test_empty_filters_match_all() -> None:
    assert class_matches_filter("car") is True
    assert class_matches_filter("truck", object_classes=None, object_families=None) is True
    assert class_matches_filter("person", object_classes=[], object_families=[]) is True
    assert expand_object_filter() is None
    assert expand_object_filter(object_classes=[], object_families=[]) is None
