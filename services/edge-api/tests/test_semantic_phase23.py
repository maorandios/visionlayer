"""Phase 2.3 focused unit tests — dedupe, color cache, index policy, guards."""

from __future__ import annotations

import numpy as np

from app.domain.semantic.color_attr import decide_color, score_semantic_colors
from app.domain.semantic.color_cache import (
    clear_color_prompt_cache,
    cache_stats,
    get_cached_prompt_vectors,
    put_prompt_vectors,
)
from app.domain.semantic.index_policy import EfficientObjectGate, compact_hsv_scores
from app.domain.semantic.search_service import dedupe_adjacent_objects
from app.domain.semantic.vector_store import ObjectVectorRecord


def _obj(
    *,
    aid: str = "a1",
    cls: str = "car",
    ts: int,
    bbox: tuple[float, float, float, float],
    track_id: int | None = None,
    frame_index: int = 0,
    score: float = 0.2,
) -> ObjectVectorRecord:
    return ObjectVectorRecord(
        point_id=f"{aid}-{cls}-{ts}-{bbox[0]}",
        asset_id=aid,
        camera_id=None,
        frame_index=frame_index,
        timestamp_ms=ts,
        class_name=cls,
        confidence=0.9,
        bbox_xyxy=bbox,
        frame_width=1280,
        frame_height=720,
        crop_width=100,
        crop_height=80,
        thumbnail_rel="",
        frame_thumbnail_rel="",
        model_id="m",
        model_revision="r",
        index_config_version="obj-v1",
        sample_interval_sec=1.0,
        score=score,
        track_id=track_id,
    )


def test_dedupe_keeps_distinct_same_class_same_frame() -> None:
    a = _obj(ts=1000, bbox=(10, 10, 100, 100), frame_index=5, track_id=1)
    b = _obj(ts=1000, bbox=(400, 10, 500, 100), frame_index=5, track_id=2)
    kept = dedupe_adjacent_objects([a, b], window_sec=2.0)
    assert len(kept) == 2


def test_dedupe_collapses_same_track_nearby() -> None:
    a = _obj(ts=1000, bbox=(10, 10, 100, 100), track_id=7)
    b = _obj(ts=1500, bbox=(12, 12, 102, 102), track_id=7)
    kept = dedupe_adjacent_objects([a, b], window_sec=2.0)
    assert len(kept) == 1


def test_color_prompt_cache_roundtrip() -> None:
    clear_color_prompt_cache()
    prompts = {"red": "a red car", "blue": "a blue car"}
    vecs = np.eye(2, 8, dtype=np.float32)
    # pad to look like embeddings
    vecs = np.random.default_rng(0).standard_normal((2, 8)).astype(np.float32)
    put_prompt_vectors(
        model_id="m",
        model_revision="r",
        object_class="car",
        prompts=prompts,
        vectors=vecs,
    )
    hit = get_cached_prompt_vectors(
        model_id="m",
        model_revision="r",
        object_class="car",
        prompts=prompts,
        dim=8,
    )
    assert hit is not None
    assert "red" in hit
    assert cache_stats()["size"] >= 2
    clear_color_prompt_cache()


def test_decide_color_uses_indexed_hsv_without_crop() -> None:
    dec = decide_color(
        requested="red",
        object_class="car",
        crop_bgr=None,
        crop_embedding=None,
        provider=None,
        hsv_scores={"red": 0.7, "blue": 0.05, "unknown": 0.0},
    )
    assert dec.accepted is True


def test_efficient_gate_skips_redundant_track() -> None:
    gate = EfficientObjectGate(refresh_sec=5.0, min_conf=0.45, min_area_px=100)
    ok1, r1 = gate.should_index(
        track_id=1,
        class_name="person",
        confidence=0.8,
        crop_area=5000,
        timestamp_ms=0,
        policy="efficient",
    )
    ok2, r2 = gate.should_index(
        track_id=1,
        class_name="person",
        confidence=0.81,
        crop_area=5100,
        timestamp_ms=1000,
        policy="efficient",
    )
    assert ok1 and r1 == "first_track_obs"
    assert not ok2 and r2 == "track_redundant"


def test_baseline_policy_keeps_all_quality_pass() -> None:
    gate = EfficientObjectGate()
    ok, reason = gate.should_index(
        track_id=1,
        class_name="car",
        confidence=0.9,
        crop_area=5000,
        timestamp_ms=0,
        policy="baseline",
    )
    assert ok and reason == "baseline_all"


def test_compact_hsv_marks_unknown_when_empty() -> None:
    assert compact_hsv_scores({}) == {"unknown": 1.0}
