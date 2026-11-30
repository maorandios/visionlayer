"""Real SigLIP2 + Qdrant E2E (opt-in). Set VL_SEMANTIC_E2E=1 to enable."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("VL_SEMANTIC_E2E", "").strip() not in {"1", "true", "yes"},
    reason="Set VL_SEMANTIC_E2E=1 to run real embedding E2E",
)

VIDEO = Path(r"C:\VISIONLAYER\data\test-videos\vlab_3a278782bcc3.mp4")


@pytest.mark.skipif(not VIDEO.exists(), reason="PEOPLE.mp4 test asset missing")
def test_real_index_search_thumbnail_timestamp(tmp_path, monkeypatch):
    monkeypatch.setenv("VL_SEMANTIC_USE_MOCK", "false")
    from app.domain.semantic.embeddings import get_embedding_provider, reset_embedding_provider
    from app.domain.semantic import indexer as semantic_indexer
    from app.domain.semantic.paths import semantic_root, thumbnails_dir
    from app.domain.semantic.search_service import SemanticSearchService
    from app.domain.semantic.vector_store import get_vector_store, reset_vector_store

    # Isolate store under tmp if possible — use default semantic root but unique asset id
    reset_embedding_provider()
    reset_vector_store()

    asset_id = "vlab_e2e_people_tmp"
    provider = get_embedding_provider(execution_provider="auto", force_reload=True)
    info = provider.device_info()
    assert info.get("dim", 0) > 0
    assert info.get("mock") is False

    import time

    job = semantic_indexer.start_index_job(
        asset_id=asset_id,
        camera_id=None,
        video_path=str(VIDEO),
        duration_sec=13.64,
        fps=25.0,
        sample_interval_sec=2.0,
        execution_provider="auto",
        mock=False,
    )
    while job.status in {"pending", "indexing"}:
        time.sleep(0.3)
    assert job.status == "completed", job.error_he
    assert job.stored_embeddings >= 5

    thumb_root = thumbnails_dir(asset_id)
    thumbs = list(thumb_root.glob("*.jpg"))
    assert thumbs, "expected thumbnails on disk"

    svc = SemanticSearchService(execution_provider="auto", mock=False)
    hits = svc.search(query="people walking", asset_ids=[asset_id], limit=10)
    assert hits, "expected at least one hit"
    assert hits[0].asset_id == asset_id
    assert hits[0].timestamp_ms >= 0
    assert hits[0].thumbnail_rel.startswith(asset_id)

    # Idempotent reindex should not explode frame count unboundedly
    job2 = semantic_indexer.start_index_job(
        asset_id=asset_id,
        camera_id=None,
        video_path=str(VIDEO),
        duration_sec=13.64,
        fps=25.0,
        sample_interval_sec=2.0,
        execution_provider="auto",
        mock=False,
    )
    while job2.status in {"pending", "indexing"}:
        time.sleep(0.3)
    assert job2.status == "completed"
    store = get_vector_store()
    assert store.count_frames(asset_id=asset_id) == job2.stored_embeddings

    semantic_indexer.delete_asset_index(asset_id)
    assert store.count_frames(asset_id=asset_id) == 0
    assert semantic_root().exists()
