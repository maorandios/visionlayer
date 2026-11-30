"""Unit tests for semantic sampler, dedupe, mock embeddings, and vector store."""

from __future__ import annotations

import tempfile
from pathlib import Path

import cv2
import numpy as np
import pytest

from app.domain.semantic.embeddings import MockEmbeddingProvider
from app.domain.semantic.sampler import (
    estimate_sample_count,
    iter_sampled_frames,
    normalize_sample_interval,
    write_thumbnail,
)
from app.domain.semantic.search_service import dedupe_adjacent, normalize_limit
from app.domain.semantic.vector_store import FrameVectorRecord, SemanticVectorStore


def test_normalize_sample_interval_snaps() -> None:
    assert normalize_sample_interval(0.6) == 0.5
    assert normalize_sample_interval(1.2) == 1.0
    assert normalize_sample_interval(None) == 1.0


def test_estimate_sample_count() -> None:
    assert estimate_sample_count(duration_sec=10, fps=25, interval_sec=1.0) == 11
    assert estimate_sample_count(duration_sec=0, fps=25, interval_sec=1.0) == 0


def test_normalize_limit() -> None:
    assert normalize_limit(20) == 20
    assert normalize_limit(15) == 10
    assert normalize_limit(None) == 20


def test_mock_embeddings_deterministic() -> None:
    p = MockEmbeddingProvider()
    img = np.zeros((64, 64, 3), dtype=np.uint8)
    a = p.embed_images([img])
    b = p.embed_images([img])
    assert a.shape == (1, 64)
    assert np.allclose(a, b)
    t1 = p.embed_texts(["רכב לבן"])
    t2 = p.embed_texts(["רכב לבן"])
    assert np.allclose(t1, t2)


def test_dedupe_adjacent_keeps_best() -> None:
    hits = [
        FrameVectorRecord(
            point_id="1",
            asset_id="a",
            camera_id=None,
            frame_index=0,
            timestamp_ms=1000,
            width=10,
            height=10,
            thumbnail_rel="a/1.jpg",
            model_id="m",
            model_revision="r",
            index_config_version="v",
            sample_interval_sec=1.0,
            score=0.9,
        ),
        FrameVectorRecord(
            point_id="2",
            asset_id="a",
            camera_id=None,
            frame_index=1,
            timestamp_ms=1500,
            width=10,
            height=10,
            thumbnail_rel="a/2.jpg",
            model_id="m",
            model_revision="r",
            index_config_version="v",
            sample_interval_sec=1.0,
            score=0.8,
        ),
        FrameVectorRecord(
            point_id="3",
            asset_id="a",
            camera_id=None,
            frame_index=2,
            timestamp_ms=5000,
            width=10,
            height=10,
            thumbnail_rel="a/3.jpg",
            model_id="m",
            model_revision="r",
            index_config_version="v",
            sample_interval_sec=1.0,
            score=0.7,
        ),
    ]
    kept = dedupe_adjacent(hits, window_sec=2.0)
    assert [h.point_id for h in kept] == ["1", "3"]


def _write_tiny_mp4(path: Path, frames: int = 30, fps: float = 10.0) -> None:
    w, h = 64, 48
    fourcc = cv2.VideoWriter_fourcc(*"mp4v")
    writer = cv2.VideoWriter(str(path), fourcc, fps, (w, h))
    assert writer.isOpened()
    for i in range(frames):
        img = np.zeros((h, w, 3), dtype=np.uint8)
        img[:, :] = (i * 7 % 255, 40, 80)
        writer.write(img)
    writer.release()


def test_iter_sampled_frames_timestamps(tmp_path: Path) -> None:
    video = tmp_path / "tiny.mp4"
    _write_tiny_mp4(video, frames=30, fps=10.0)
    samples = list(iter_sampled_frames(video, interval_sec=1.0))
    assert len(samples) >= 2
    assert samples[0].timestamp_ms == 0
    assert samples[1].timestamp_ms == 1000
    thumb = tmp_path / "t.jpg"
    write_thumbnail(samples[0].image_bgr, thumb)
    assert thumb.is_file()


def test_vector_store_upsert_search_delete(tmp_path: Path) -> None:
    store = SemanticVectorStore(path=str(tmp_path / "qdrant"))
    coll = store.ensure_collection(dim=64, model_id="mock/hash-embed-v1", index_config_version="sem-v1")
    provider = MockEmbeddingProvider()
    img = np.full((32, 32, 3), 120, dtype=np.uint8)
    vec = provider.embed_images([img])
    ids = store.upsert_frames(
        collection=coll,
        vectors=vec,
        payloads=[
            {
                "asset_id": "asset_a",
                "camera_id": "cam",
                "frame_index": 0,
                "timestamp_ms": 0,
                "width": 32,
                "height": 32,
                "thumbnail_rel": "asset_a/000.jpg",
                "model_id": "mock/hash-embed-v1",
                "model_revision": "test",
                "index_config_version": "sem-v1",
                "sample_interval_sec": 1.0,
            }
        ],
    )
    assert len(ids) == 1
    q = provider.embed_images([img])[0]
    hits = store.search(collection=coll, query_vector=q, limit=5, asset_ids=["asset_a"])
    assert len(hits) == 1
    assert hits[0].asset_id == "asset_a"
    removed = store.delete_asset_vectors(
        asset_id="asset_a", model_id="mock/hash-embed-v1", index_config_version="sem-v1"
    )
    assert removed >= 1
    assert store.count_frames(model_id="mock/hash-embed-v1", asset_id="asset_a") == 0
