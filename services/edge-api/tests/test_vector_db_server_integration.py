"""Phase 3.1 - integration tests against a REAL Qdrant Server (opt-in).

Enable with:  VL_TEST_QDRANT_URL=http://127.0.0.1:6335   (the isolated *eval* server)
Without the variable every test is skipped, so the normal suite never needs Docker.

Safety: the operational server (port 6333) is refused. Every test uses a unique collection suffix and
removes only the collections it created.
"""

from __future__ import annotations

import os
import uuid
from urllib.parse import urlparse

import numpy as np
import pytest

from app.core.config import get_settings
from app.domain.semantic import vector_migration as vm
from app.domain.semantic.vector_store import (
    SemanticVectorStore,
    reset_vector_store,
)

_URL = os.environ.get("VL_TEST_QDRANT_URL", "").strip()

pytestmark = pytest.mark.skipif(not _URL, reason="set VL_TEST_QDRANT_URL to run Qdrant Server integration tests")

if _URL and urlparse(_URL).port == 6333:  # pragma: no cover - guard
    raise RuntimeError("Refusing to run integration tests against the operational Qdrant (:6333). Use the eval server.")


@pytest.fixture
def server_store(monkeypatch: pytest.MonkeyPatch, tmp_path):
    suffix = f"_it{uuid.uuid4().hex[:8]}"
    monkeypatch.setenv("VL_VECTOR_DB_MODE", "server")
    monkeypatch.setenv("VL_QDRANT_URL", _URL)
    monkeypatch.setenv("VL_QDRANT_COLLECTION_SUFFIX", suffix)
    monkeypatch.setenv("VL_SEMANTIC_DATA_DIR", str(tmp_path / "sem"))
    get_settings.cache_clear()
    reset_vector_store()
    store = SemanticVectorStore(url=_URL)
    created: list[str] = []
    yield store, created, suffix
    store.close()
    cleaner = SemanticVectorStore(url=_URL)
    for name in list(cleaner.list_collection_names()):
        if name.endswith(suffix):  # only collections created by this test
            cleaner._client.delete_collection(name)  # noqa: SLF001
    cleaner.close()
    reset_vector_store()
    get_settings.cache_clear()


def _unit(n: int, d: int = 16, seed: int = 3) -> np.ndarray:
    v = np.random.default_rng(seed).normal(size=(n, d)).astype(np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def _scene(i: int, asset: str) -> dict:
    return {
        "kind": "scene", "asset_id": asset, "camera_id": "c", "frame_index": i, "timestamp_ms": i * 1000,
        "width": 8, "height": 8, "thumbnail_rel": f"{asset}/{i}.jpg", "model_id": "m", "model_revision": "r",
        "index_config_version": "sem-v1", "sample_interval_sec": 1.0,
    }


def _obj(i: int, asset: str, cls: str) -> dict:
    return {
        **_scene(i, asset), "kind": "object", "class_name": cls, "confidence": 0.9,
        "bbox_xyxy": [1, 2, 3, 4], "frame_width": 8, "frame_height": 8, "crop_width": 2, "crop_height": 2,
        "frame_thumbnail_rel": f"{asset}/{i}.jpg", "index_config_version": "obj-v1", "track_id": i,
        "color_name": "red", "color_hsv_version": 1, "index_policy": "baseline",
    }


def test_server_ping_and_status_use_real_server(server_store) -> None:
    store, _, _ = server_store
    ping = store.ping()
    assert ping["ok"] is True and ping["error"] is None
    assert store.mode == "server"
    assert store.server_version()
    snap = store.status_snapshot()
    assert snap["mode"] == "server" and snap["last_error"] is None and snap["last_ok_at"]
    assert "api_key" not in str(snap).lower()


def test_upsert_search_filter_delete_roundtrip(server_store) -> None:
    store, _, _ = server_store
    scene = store.ensure_collection(dim=16, model_id="m", index_config_version="sem-v1")
    obj = store.ensure_object_collection(dim=16, model_id="m", index_config_version="obj-v1")
    vecs = _unit(12)
    store.upsert_frames(collection=scene, vectors=vecs, payloads=[_scene(i, "a" if i < 6 else "b") for i in range(12)])
    classes = ["car", "person", "truck"]
    store.upsert_objects(
        collection=obj, vectors=_unit(12, seed=5),
        payloads=[_obj(i, "a" if i < 6 else "b", classes[i % 3]) for i in range(12)],
    )
    assert store._count(name=scene) == 12  # noqa: SLF001
    hits = store.search(collection=scene, query_vector=vecs[0], limit=3)
    assert hits[0].score is not None and hits[0].score > 0.99
    only_b = store.search(collection=scene, query_vector=vecs[0], limit=20, asset_ids=["b"])
    assert only_b and all(h.asset_id == "b" for h in only_b)
    cars = store.search_objects(collection=obj, query_vector=_unit(1, seed=5)[0], limit=20, class_names=["car"])
    assert cars and all(h.class_name == "car" for h in cars)
    # server-side payload indexes exist for the filter fields
    info = store._client.get_collection(obj)  # noqa: SLF001
    assert {"asset_id", "class_name"} <= set((info.payload_schema or {}).keys())
    # asset delete only touches that asset
    assert store.delete_asset_vectors(asset_id="a", model_id="m", index_config_version="sem-v1") == 6
    assert store._count(name=scene) == 6  # noqa: SLF001


def test_data_persists_across_client_reconnect(server_store) -> None:
    store, _, suffix = server_store
    scene = store.ensure_collection(dim=16, model_id="m", index_config_version="sem-v1")
    store.upsert_frames(collection=scene, vectors=_unit(5), payloads=[_scene(i, "a") for i in range(5)])
    store.close()
    again = SemanticVectorStore(url=_URL)
    try:
        assert again._count(name=scene) == 5  # noqa: SLF001
    finally:
        again.close()


def test_server_storage_report_is_labelled_and_never_scans_local_dir(server_store) -> None:
    store, _, _ = server_store
    scene = store.ensure_collection(dim=16, model_id="m", index_config_version="sem-v1")
    store.upsert_frames(collection=scene, vectors=_unit(5), payloads=[_scene(i, "a") for i in range(5)])
    rep = store.storage_report()
    assert rep["source"] == "qdrant_server_telemetry" and rep["kind"] == "logical_data_bytes"
    assert rep["on_disk_bytes_available"] is False


def test_real_migration_local_to_server_is_idempotent_and_verified(server_store, tmp_path) -> None:
    """Local (embedded) -> real Server with the production migration code, into suffixed collections."""
    store, _, suffix = server_store
    src_path = tmp_path / "srcq"
    src = SemanticVectorStore(path=str(src_path))
    scene = src.ensure_collection(dim=16, model_id="m", index_config_version="sem-v1")
    v = _unit(20, seed=9)
    src.upsert_frames(collection=scene, vectors=v, payloads=[_scene(i, "a") for i in range(20)])
    src.close()

    from qdrant_client import QdrantClient

    client = QdrantClient(url=_URL)
    try:
        opts = vm.MigrationOptions(
            source_path=src_path, dest_url=_URL, dest_client=client,
            manifest_dir=tmp_path / "mig", skip_backup=True, batch_size=7,
        )
        r1 = vm.run_migration(opts)
        r2 = vm.run_migration(opts)
    finally:
        client.close()
    assert r1["ok"] is True and r2["ok"] is True
    names = [n for n in store.list_collection_names() if n.endswith(suffix)]
    assert names
    assert store._count(name=names[0]) == 20  # noqa: SLF001
