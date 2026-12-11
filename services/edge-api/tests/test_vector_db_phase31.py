"""Phase 3.1 - vector database modes, failure handling and migration (NO Docker required).

Server-specific behaviour against a real Qdrant Server lives in test_vector_db_server_integration.py
(opt-in via VL_TEST_QDRANT_URL). Everything here runs with embedded Qdrant Local or with a closed port.
"""

from __future__ import annotations

import json
import socket
import time
from pathlib import Path

import numpy as np
import pytest
from httpx import AsyncClient

from app.core.config import get_settings
from app.domain.semantic import vector_config as vc
from app.domain.semantic import vector_migration as vm
from app.domain.semantic.vector_store import (
    SemanticVectorStore,
    VectorStoreUnavailable,
    collection_name,
    is_transient_error,
    object_collection_name,
    reset_vector_store,
)

_ENV_VARS = (
    "VL_VECTOR_DB_MODE",
    "VL_QDRANT_URL",
    "VL_QDRANT_API_KEY",
    "VL_QDRANT_TIMEOUT_SEC",
    "VL_QDRANT_MAX_ATTEMPTS",
    "VL_QDRANT_LOCAL_PATH",
    "VL_QDRANT_COLLECTION_SUFFIX",
    "VL_QDRANT_ALLOW_REMOTE",
)


@pytest.fixture(autouse=True)
def _vdb_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    for name in _ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("VL_SEMANTIC_DATA_DIR", str(tmp_path / "sem"))
    get_settings.cache_clear()
    reset_vector_store()
    yield
    reset_vector_store()
    get_settings.cache_clear()


def _closed_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _dead_server_env(monkeypatch: pytest.MonkeyPatch) -> str:
    url = f"http://127.0.0.1:{_closed_port()}"
    monkeypatch.setenv("VL_VECTOR_DB_MODE", "server")
    monkeypatch.setenv("VL_QDRANT_URL", url)
    monkeypatch.setenv("VL_QDRANT_MAX_ATTEMPTS", "2")
    monkeypatch.setenv("VL_QDRANT_TIMEOUT_SEC", "2")
    get_settings.cache_clear()
    reset_vector_store()
    return url


# ----------------------------------------------------------------------------- mode selection
def test_default_mode_is_local_for_isolated_runs() -> None:
    cfg = vc.resolve_vector_db_config()
    assert cfg.mode == "local"
    assert cfg.url is None
    assert cfg.source == "default"


def test_url_implies_server_and_explicit_server_uses_default_url(monkeypatch) -> None:
    monkeypatch.setenv("VL_QDRANT_URL", "http://127.0.0.1:6333")
    assert vc.resolve_vector_db_config().mode == "server"
    monkeypatch.delenv("VL_QDRANT_URL")
    monkeypatch.setenv("VL_VECTOR_DB_MODE", "server")
    cfg = vc.resolve_vector_db_config()
    assert cfg.mode == "server" and cfg.url == vc.DEFAULT_SERVER_URL


def test_explicit_mode_beats_url_and_state_file(monkeypatch) -> None:
    vc.write_primary_state({"primary": "server", "url": "http://127.0.0.1:6333"})
    monkeypatch.setenv("VL_ENV", "development")
    monkeypatch.setenv("VL_VECTOR_DB_MODE", "local")
    monkeypatch.setenv("VL_QDRANT_URL", "http://127.0.0.1:6333")
    assert vc.resolve_vector_db_config().mode == "local"


def test_primary_state_file_selects_server_except_in_tests(monkeypatch) -> None:
    vc.write_primary_state({"primary": "server", "url": "http://127.0.0.1:6333"})
    monkeypatch.setenv("VL_ENV", "development")
    cfg = vc.resolve_vector_db_config()
    assert cfg.mode == "server" and cfg.source.startswith("state_file")
    monkeypatch.setenv("VL_ENV", "test")
    assert vc.resolve_vector_db_config().mode == "local"  # unit tests stay isolated


def test_rollback_state_file_returns_to_local(monkeypatch) -> None:
    vc.write_primary_state({"primary": "local", "previous_primary": "server"})
    monkeypatch.setenv("VL_ENV", "development")
    assert vc.resolve_vector_db_config().mode == "local"


def test_unsafe_or_invalid_configuration_is_refused(monkeypatch) -> None:
    monkeypatch.setenv("VL_VECTOR_DB_MODE", "cloud")
    with pytest.raises(vc.VectorDbConfigError):
        vc.resolve_vector_db_config()
    monkeypatch.setenv("VL_VECTOR_DB_MODE", "server")
    monkeypatch.setenv("VL_QDRANT_URL", "http://qdrant.example.com:6333")
    with pytest.raises(vc.VectorDbConfigError):
        vc.resolve_vector_db_config()
    monkeypatch.setenv("VL_QDRANT_URL", "https://abc.eu-central.aws.cloud.qdrant.io:6333")
    monkeypatch.setenv("VL_QDRANT_ALLOW_REMOTE", "true")
    with pytest.raises(vc.VectorDbConfigError):  # cloud is never allowed
        vc.resolve_vector_db_config()
    monkeypatch.setenv("VL_QDRANT_URL", "http://qdrant:6333")  # trusted compose network
    assert vc.resolve_vector_db_config().url == "http://qdrant:6333"
    monkeypatch.setenv("VL_QDRANT_COLLECTION_SUFFIX", "bad-suffix!")
    with pytest.raises(vc.VectorDbConfigError):
        vc.resolve_vector_db_config()


def test_public_config_never_leaks_credentials(monkeypatch) -> None:
    monkeypatch.setenv("VL_VECTOR_DB_MODE", "server")
    monkeypatch.setenv("VL_QDRANT_URL", "http://user:p4ss@127.0.0.1:6333/")
    monkeypatch.setenv("VL_QDRANT_API_KEY", "super-secret-key")
    cfg = vc.resolve_vector_db_config()
    blob = json.dumps(cfg.public_dict())
    assert "super-secret-key" not in blob and "p4ss" not in blob
    assert cfg.public_dict()["api_key_configured"] is True
    assert vc.sanitize_url("http://user:p4ss@127.0.0.1:6333/x?k=1") == "http://127.0.0.1:6333/x"
    status = json.dumps(__import__("app.domain.semantic.vector_diagnostics", fromlist=["x"]).quick_config_status())
    assert "super-secret-key" not in status and "p4ss" not in status


def test_collection_suffix_isolates_test_collections(monkeypatch) -> None:
    base_scene = collection_name(model_id="m/x", index_config_version="sem-v1")
    base_obj = object_collection_name(model_id="m/x", index_config_version="obj-v1")
    monkeypatch.setenv("VL_QDRANT_COLLECTION_SUFFIX", "_p31test")
    assert collection_name(model_id="m/x", index_config_version="sem-v1") == base_scene + "_p31test"
    assert object_collection_name(model_id="m/x", index_config_version="obj-v1") == base_obj + "_p31test"


def test_explicit_path_is_local_even_when_server_is_configured(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("VL_VECTOR_DB_MODE", "server")
    monkeypatch.setenv("VL_QDRANT_URL", "http://127.0.0.1:6333")
    store = SemanticVectorStore(path=str(tmp_path / "iso"))
    try:
        assert store.mode == "local" and store.path == str(tmp_path / "iso")
    finally:
        store.close()


def test_local_path_override(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("VL_QDRANT_LOCAL_PATH", str(tmp_path / "custom"))
    cfg = vc.resolve_vector_db_config()
    assert cfg.mode == "local" and cfg.local_path == str(tmp_path / "custom")


# ----------------------------------------------------------------------------- failure handling
def test_server_down_is_bounded_actionable_and_never_falls_back_to_local(monkeypatch, tmp_path) -> None:
    _dead_server_env(monkeypatch)
    store = SemanticVectorStore()  # constructing must not require the server
    assert store.mode == "server"
    t0 = time.perf_counter()
    with pytest.raises(VectorStoreUnavailable) as ei:
        store.count_frames()
    elapsed = time.perf_counter() - t0
    assert elapsed < 10, "retries must be bounded"
    assert "unavailable" in str(ei.value)
    with pytest.raises(VectorStoreUnavailable):
        store.search(collection="x", query_vector=np.ones(8, dtype=np.float32))
    with pytest.raises(VectorStoreUnavailable):
        store.upsert_frames(collection="x", vectors=np.ones((1, 8), dtype=np.float32), payloads=[{"asset_id": "a"}])
    snap = store.status_snapshot()
    assert snap["mode"] == "server"
    assert snap["consecutive_failures"] >= 1 and snap["last_error"]
    # No silent fallback: no embedded database was created anywhere.
    assert not (tmp_path / "sem" / "qdrant").exists()
    assert store.mode == "server"


def test_calls_fail_fast_while_server_is_known_down_and_recover_immediately(monkeypatch) -> None:
    _dead_server_env(monkeypatch)
    monkeypatch.setenv("VL_QDRANT_MAX_ATTEMPTS", "3")
    get_settings.cache_clear()
    reset_vector_store()
    store = SemanticVectorStore()
    with pytest.raises(VectorStoreUnavailable):
        store.count_frames()  # full retry budget: 3 attempts -> 2 retries
    with pytest.raises(VectorStoreUnavailable):
        store.count_frames()  # >=2 consecutive failures recorded -> single attempt now
    retries_after_two = store.status_snapshot()["retries_total"]
    assert retries_after_two == 2
    with pytest.raises(VectorStoreUnavailable):
        store.count_frames()
    assert store.status_snapshot()["retries_total"] == retries_after_two  # no further retries
    # A success resets the failure streak, restoring the normal retry budget.
    store._note_ok(1.0)  # noqa: SLF001
    assert store.status_snapshot()["consecutive_failures"] == 0


def test_ping_reports_failure_without_raising(monkeypatch) -> None:
    _dead_server_env(monkeypatch)
    store = SemanticVectorStore()
    res = store.ping()
    assert res["ok"] is False and res["error"] and res["collections"] == []


def test_transient_errors_retry_then_succeed_and_other_errors_do_not(monkeypatch) -> None:
    from qdrant_client.http.exceptions import ResponseHandlingException

    _dead_server_env(monkeypatch)
    store = SemanticVectorStore()
    calls = {"n": 0}

    def flaky() -> str:
        calls["n"] += 1
        if calls["n"] == 1:
            raise ResponseHandlingException(ConnectionError("boom"))
        return "ok"

    assert store._call("probe", flaky, attempts=3) == "ok"
    assert calls["n"] == 2
    assert store.status_snapshot()["retries_total"] == 1

    calls["n"] = 0

    def bad() -> None:
        calls["n"] += 1
        raise ValueError("not transient")

    with pytest.raises(ValueError):
        store._call("probe", bad, attempts=3)
    assert calls["n"] == 1  # never retried


def test_transient_classification() -> None:
    import httpx
    from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse

    assert is_transient_error(ResponseHandlingException(Exception("x")))
    assert is_transient_error(httpx.ConnectError("x"))
    assert is_transient_error(ConnectionRefusedError())
    assert is_transient_error(UnexpectedResponse(503, "x", b"", None))
    assert not is_transient_error(UnexpectedResponse(404, "x", b"", None))
    assert not is_transient_error(ValueError("x"))


# ----------------------------------------------------------------------------- health / API behaviour
@pytest.fixture
def semantic_flags(monkeypatch):
    monkeypatch.setenv("FEATURE_SEMANTIC_SEARCH", "true")
    monkeypatch.setenv("VL_SEMANTIC_USE_MOCK", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_health_stays_ok_and_reports_mode_when_server_down(
    client: AsyncClient, monkeypatch, semantic_flags
) -> None:
    _dead_server_env(monkeypatch)
    h = await client.get("/health")
    assert h.status_code == 200
    body = h.json()
    assert body["status"] == "ok"
    assert body["vector_db"]["mode"] == "server"
    assert body["vector_db"]["reachable"] is False
    r = await client.get("/ready")
    assert r.status_code == 200
    rb = r.json()
    assert rb["status"] == "ok"  # semantic DB must not degrade detection/rules readiness
    assert rb["checks"]["vector_db"] is False


@pytest.mark.asyncio
async def test_health_local_mode_reports_reachable(client: AsyncClient) -> None:
    body = (await client.get("/health")).json()
    assert body["vector_db"] == {"mode": "local", "url": None, "reachable": True}


@pytest.mark.asyncio
async def test_semantic_endpoints_report_actionable_errors_when_server_down(
    client: AsyncClient, auth_headers: dict[str, str], monkeypatch, semantic_flags
) -> None:
    _dead_server_env(monkeypatch)
    st = await client.get("/api/v1/semantic/status", headers=auth_headers)
    assert st.status_code == 200
    body = st.json()
    assert body["vector_db"]["mode"] == "server"
    assert body["vector_db"]["connected"] is False
    assert "Qdrant" in body["vector_db"]["message_he"]
    assert body["vector_storage_bytes"] is None  # never fabricated
    assert body["storage"]["qdrant_total"]["available"] is False
    # Counts are unavailable (null), never a fabricated 0.
    assert body["indexed_frame_count"] is None and body["indexed_object_count"] is None
    assert body["indexed_video_count"] is None
    assert body["vector_db"]["collections"]["scene"] is None
    assert "api_key" not in json.dumps(body["vector_db"]).replace("api_key_configured", "")

    # Indexing is refused up front with an actionable 503 (no job is accepted, no other DB is used).
    ix_start = await client.post(
        "/api/v1/semantic/index", headers=auth_headers, json={"asset_ids": ["whatever"]}
    )
    assert ix_start.status_code == 503
    assert ix_start.json()["error"]["code"] == "vector_db_unavailable"

    s = await client.post("/api/v1/semantic/search", headers=auth_headers, json={"query": "red car"})
    assert s.status_code == 503
    assert s.json()["error"]["code"] == "vector_db_unavailable"
    assert "Qdrant" in s.json()["error"]["message"]

    ix = await client.get("/api/v1/semantic/indexes", headers=auth_headers)
    # No assets in a fresh test DB -> nothing to query; endpoint must still answer.
    assert ix.status_code in (200, 503)


@pytest.mark.asyncio
async def test_rules_and_events_keep_working_when_vector_db_is_down(
    client: AsyncClient, auth_headers: dict[str, str], monkeypatch, semantic_flags
) -> None:
    _dead_server_env(monkeypatch)
    ok = await client.post(
        "/api/v1/cameras", headers=auth_headers, json={"id": "cam_01", "name": "מחסן", "enabled": True}
    )
    assert ok.status_code == 201, ok.text
    zone = await client.post(
        "/api/v1/cameras/cam_01/zones",
        headers=auth_headers,
        json={
            "id": "warehouse",
            "name": "אזור",
            "points": [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]],
            "enabled": True,
        },
    )
    assert zone.status_code == 201, zone.text
    rule = await client.post(
        "/api/v1/rules",
        headers=auth_headers,
        json={
            "id": "rule_vdb",
            "name": "אדם",
            "enabled": True,
            "conditions": {
                "object_classes": ["person"],
                "camera_id": "cam_01",
                "zone_id": "warehouse",
                "min_duration_seconds": 5,
                "schedule": {"from": "00:00", "to": "23:59"},
            },
            "actions": [{"type": "push_notification"}],
            "cooldown_seconds": 60,
        },
    )
    assert rule.status_code == 201, rule.text
    resp = await client.post(
        "/api/v1/simulate/scenario",
        headers=auth_headers,
        json={
            "scenario": "person_loiter_zone",
            "camera_id": "cam_01",
            "zone_id": "warehouse",
            "track_id": 7,
            "base_timestamp": time.time(),
            "duration_seconds": 6,
        },
    )
    assert resp.status_code == 200, resp.text
    assert len(resp.json()["event_ids"]) >= 1  # rules engine unaffected by the dead vector DB


def test_shared_consumer_counts_gaps_and_never_raises_when_server_down(monkeypatch) -> None:
    from app.domain.semantic.shared_consumer import SharedSemanticConsumer

    _dead_server_env(monkeypatch)

    class Counters:
        semantic_queue_drops = 0
        semantic_coverage_gaps = 0

    counters = Counters()
    consumer = SharedSemanticConsumer(
        asset_id="a_p31", camera_id="c", session_id="s_p31", mock=True, max_queue=8, counters=counters
    )
    consumer.start()
    img = np.zeros((64, 64, 3), dtype=np.uint8)
    for i in range(3):
        assert consumer.submit_frame(
            frame_index=i, timestamp_sec=float(i), width=64, height=64, image_bgr=img, detections=[]
        )
    deadline = time.time() + 15
    while consumer.coverage_gaps < 3 and time.time() < deadline:
        time.sleep(0.1)
    consumer.stop(timeout=10)
    assert consumer.coverage_gaps == 3
    assert counters.semantic_coverage_gaps == 3
    assert counters.semantic_queue_drops == 0  # gaps from the DB, not from queue overflow
    assert consumer.last_error and "vector_db" in consumer.last_error
    assert consumer.stored_scenes == 0 and consumer.stored_objects == 0


# ----------------------------------------------------------------------------- collection schema
def test_local_collection_schema_and_summary(tmp_path) -> None:
    store = SemanticVectorStore(path=str(tmp_path / "q"))
    try:
        name = store.ensure_collection(dim=64, model_id="mock/hash-embed-v1", index_config_version="sem-v1")
        s = store.collection_summary(name)
        assert s and s["vector_size"] == 64 and s["distance"].lower() == "cosine"
        assert s["points_count"] == 0
        assert store.collection_summary("does_not_exist") is None
        rep = store.storage_report()
        assert rep["source"] == "local_directory_scan" and rep["available"] is True
        # dimension mismatch is refused, never silently recreated
        store._ensured.clear()
        with pytest.raises(RuntimeError):
            store.ensure_collection(dim=32, model_id="mock/hash-embed-v1", index_config_version="sem-v1")
    finally:
        store.close()


# ----------------------------------------------------------------------------- migration (Local -> Local stand-in)
def _unit(v: np.ndarray) -> np.ndarray:
    return (v / np.linalg.norm(v, axis=1, keepdims=True)).astype(np.float32)


def _scene_payload(i: int, asset: str) -> dict:
    return {
        "kind": "scene",
        "asset_id": asset,
        "camera_id": "cam",
        "frame_index": i * 30,
        "timestamp_ms": i * 1000,
        "width": 64,
        "height": 48,
        "thumbnail_rel": f"{asset}/{i:09d}.jpg",
        "model_id": "mock/hash-embed-v1",
        "model_revision": "rev1",
        "index_config_version": "sem-v1",
        "sample_interval_sec": 1.0,
    }


def _object_payload(i: int, asset: str) -> dict:
    return {
        "kind": "object",
        "asset_id": asset,
        "camera_id": "cam",
        "frame_index": i * 30,
        "timestamp_ms": i * 1000,
        "class_name": ["car", "person", "truck"][i % 3],
        "confidence": 0.5 + (i % 5) / 10,
        "bbox_xyxy": [10, 10, 50 + i, 60 + i],
        "frame_width": 64,
        "frame_height": 48,
        "crop_width": 40,
        "crop_height": 50,
        "thumbnail_rel": f"{asset}/{i:09d}_01_car.jpg",
        "frame_thumbnail_rel": f"{asset}/{i:09d}.jpg",
        "model_id": "mock/hash-embed-v1",
        "model_revision": "rev1",
        "index_config_version": "obj-v1",
        "sample_interval_sec": 1.0,
        "track_id": i,
        "color_hsv_version": 1,
        "color_name": "red",
        "index_policy": "baseline",
    }


@pytest.fixture
def source_db(tmp_path):
    """Source Local database with a scene and an object collection + thumbnails + sqlite state."""
    import sqlite3

    root = tmp_path / "semantic"
    qpath = root / "qdrant"
    store = SemanticVectorStore(path=str(qpath))
    rng = np.random.default_rng(7)
    scene = store.ensure_collection(dim=16, model_id="mock/hash-embed-v1", index_config_version="sem-v1")
    obj = store.ensure_object_collection(dim=16, model_id="mock/hash-embed-v1", index_config_version="obj-v1")
    n_scene, n_obj = 12, 30
    store.upsert_frames(
        collection=scene,
        vectors=_unit(rng.normal(size=(n_scene, 16))),
        payloads=[_scene_payload(i, "asset_a" if i < 8 else "asset_b") for i in range(n_scene)],
    )
    store.upsert_objects(
        collection=obj,
        vectors=_unit(rng.normal(size=(n_obj, 16))),
        payloads=[_object_payload(i, "asset_a" if i < 20 else "asset_b") for i in range(n_obj)],
    )
    store.close()
    # thumbnails + app database
    for i in range(n_scene):
        a = "asset_a" if i < 8 else "asset_b"
        (root / "thumbnails" / a).mkdir(parents=True, exist_ok=True)
        (root / "thumbnails" / a / f"{i:09d}.jpg").write_bytes(b"jpg")
    for i in range(n_obj):
        a = "asset_a" if i < 20 else "asset_b"
        (root / "object-thumbnails" / a).mkdir(parents=True, exist_ok=True)
        (root / "object-thumbnails" / a / f"{i:09d}_01_car.jpg").write_bytes(b"jpg")
        (root / "thumbnails" / a).mkdir(parents=True, exist_ok=True)
        (root / "thumbnails" / a / f"{i:09d}.jpg").write_bytes(b"jpg")
    video = tmp_path / "v.mp4"
    video.write_bytes(b"x")
    db = tmp_path / "app.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE video_lab_assets (id TEXT PRIMARY KEY, stored_path TEXT)")
    con.execute(
        "CREATE TABLE semantic_index_states (asset_id TEXT PRIMARY KEY, status TEXT, indexed_frames INT, indexed_objects INT)"
    )
    con.executemany("INSERT INTO video_lab_assets VALUES (?,?)", [("asset_a", str(video)), ("asset_b", str(video))])
    con.executemany(
        "INSERT INTO semantic_index_states VALUES (?,?,?,?)",
        [("asset_a", "completed", 8, 20), ("asset_b", "completed", 4, 10)],
    )
    con.commit()
    con.close()
    return {"root": root, "qdrant": qpath, "sqlite": db, "tmp": tmp_path, "scene": scene, "obj": obj}


def _opts(src, dest_client, **kw) -> vm.MigrationOptions:
    base = dict(
        source_path=src["qdrant"],
        dest_url="http://127.0.0.1:6333",  # unused: dest_client injected
        dest_client=dest_client,
        sqlite_path=src["sqlite"],
        semantic_root=src["root"],
        manifest_dir=src["tmp"] / "migrations",
        backup_dir=src["tmp"] / "backup",
        batch_size=7,
    )
    base.update(kw)
    return vm.MigrationOptions(**base)


@pytest.fixture
def dest_client(tmp_path):
    from qdrant_client import QdrantClient

    c = QdrantClient(path=str(tmp_path / "dest"))
    yield c
    c.close()


def _src_manifest(path: Path) -> dict:
    return {k: v for k, v in vm.dir_manifest(path).items() if k != ".lock"}


def test_migration_dry_run_changes_nothing(source_db, dest_client) -> None:
    before = _src_manifest(source_db["qdrant"])
    rep = vm.run_migration(_opts(source_db, dest_client, dry_run=True))
    assert rep["ok"] and rep["exit_code"] == vm.EXIT_OK and rep["mode"] == "dry-run"
    assert {c["name"] for c in rep["collections"]} == {source_db["scene"], source_db["obj"]}
    assert dest_client.get_collections().collections == []  # nothing created
    assert not (source_db["tmp"] / "backup").exists()  # no backup in dry-run
    assert _src_manifest(source_db["qdrant"]) == before


def test_migration_copies_everything_and_verifies(source_db, dest_client) -> None:
    before = _src_manifest(source_db["qdrant"])
    rep = vm.run_migration(_opts(source_db, dest_client, activate=True))
    assert rep["ok"], rep["errors"]
    assert rep["exit_code"] == vm.EXIT_OK
    assert rep["backup"]["verified"] is True
    by = {c["name"]: c for c in rep["collections"]}
    assert by[source_db["scene"]]["copied"] == 12 and by[source_db["obj"]]["copied"] == 30
    for c in by.values():
        v = c["verification"]
        assert v["ok"] and v["counts_ok"] and v["missing_in_destination"] == 0
        assert v["vector_mismatches"] == 0 and v["payload_mismatches"] == 0
        assert v["max_vector_abs_diff"] < 1e-5
        assert v["search_parity"]["top1_same"] == v["search_parity"]["checked"] > 0
    ov = by[source_db["obj"]]["verification"]
    assert ov["points_with_bbox"] == 30 and ov["points_with_color_metadata"] == 30
    assert ov["points_with_track_id"] == 30
    assert ov["classes"] == {"car": 10, "person": 10, "truck": 10}
    # ids/payloads preserved
    src_ids = {str(p.id) for p in _scroll(dest_client, source_db["obj"])}
    assert len(src_ids) == 30
    ref = rep["app_references"]
    assert ref["ok"] and ref["thumbnails_missing"] == {"scene": 0, "object_crop": 0, "object_frame": 0}
    assert ref["sqlite"]["index_state_count_mismatch"] == []
    # Source untouched; backup identical; primary state written only after verification
    assert _src_manifest(source_db["qdrant"]) == before
    backup_files = {
        k: v
        for k, v in vm.dir_manifest(source_db["tmp"] / "backup").items()
        if k not in (".lock", "BACKUP_MANIFEST.json")
    }
    assert backup_files == before  # byte-identical (size + SHA-256) copy of the source
    state = json.loads((source_db["root"] / vc.PRIMARY_STATE_FILENAME).read_text(encoding="utf-8"))
    assert state["primary"] == "server" and state["previous_primary"] == "local"


def _scroll(client, name):
    out, off = [], None
    while True:
        pts, off = client.scroll(name, limit=50, offset=off, with_payload=True, with_vectors=True)
        out += pts
        if off is None:
            return out


def test_migration_is_idempotent(source_db, dest_client) -> None:
    first = vm.run_migration(_opts(source_db, dest_client, backup_dir=source_db["tmp"] / "b1"))
    assert first["ok"]
    second = vm.run_migration(_opts(source_db, dest_client, backup_dir=source_db["tmp"] / "b2"))
    assert second["ok"], second["errors"]
    for c in second["collections"]:
        assert c["copied"] == 0 and c["skipped_present"] == c["source_count"]
        assert c["dest_count_after"] == c["source_count"]  # no duplicates created
    assert not any(c["created"] for c in second["collections"])


def test_migration_refuses_unknown_destination_points_but_allows_them_when_asked(
    source_db, dest_client
) -> None:
    from qdrant_client.http import models as qm

    assert vm.run_migration(_opts(source_db, dest_client, backup_dir=source_db["tmp"] / "b1"))["ok"]
    dest_client.upsert(
        source_db["obj"],
        points=[qm.PointStruct(id="11111111-1111-1111-1111-111111111111", vector=[0.1] * 16, payload={"asset_id": "new"})],
    )
    refused = vm.run_migration(_opts(source_db, dest_client, backup_dir=source_db["tmp"] / "b2"))
    assert refused["exit_code"] == vm.EXIT_REFUSED and not refused["ok"]
    assert "not in" in refused["errors"][0]
    ok = vm.run_migration(
        _opts(source_db, dest_client, backup_dir=source_db["tmp"] / "b3", allow_extra_destination=True)
    )
    assert ok["ok"], ok["errors"]
    # post-migration data is never deleted
    assert dest_client.count(source_db["obj"], exact=True).count == 31


def test_migration_refuses_incompatible_destination_schema(source_db, dest_client) -> None:
    from qdrant_client.http import models as qm

    dest_client.create_collection(
        source_db["scene"], vectors_config=qm.VectorParams(size=8, distance=qm.Distance.COSINE)
    )
    rep = vm.run_migration(_opts(source_db, dest_client))
    assert rep["exit_code"] == vm.EXIT_REFUSED
    assert "incompatible schema" in rep["errors"][0]
    assert dest_client.count(source_db["scene"], exact=True).count == 0  # untouched


def test_verify_only_detects_corruption_and_overwrite_requires_explicit_flag(source_db, dest_client) -> None:
    assert vm.run_migration(_opts(source_db, dest_client, backup_dir=source_db["tmp"] / "b1"))["ok"]
    victim = _scroll(dest_client, source_db["obj"])[0]
    dest_client.set_payload(source_db["obj"], payload={"class_name": "tampered"}, points=[victim.id])
    rep = vm.run_migration(_opts(source_db, dest_client, verify_only=True))
    assert not rep["ok"] and rep["exit_code"] == vm.EXIT_VERIFY_FAILED
    ver = [c for c in rep["collections"] if c["name"] == source_db["obj"]][0]["verification"]
    assert ver["payload_mismatches"] == 1
    # default migrate mode never overwrites existing points
    again = vm.run_migration(_opts(source_db, dest_client, backup_dir=source_db["tmp"] / "b2"))
    assert not again["ok"]
    fixed = vm.run_migration(
        _opts(source_db, dest_client, backup_dir=source_db["tmp"] / "b3", overwrite_conflicts=True)
    )
    assert fixed["ok"], fixed["errors"]


def test_failed_batches_are_reported_and_rerun_completes(source_db, dest_client) -> None:
    class Flaky:
        """Destination proxy whose upserts fail (simulating a Server outage mid-migration)."""

        def __init__(self, inner):
            self._inner = inner
            self.fail = True

        def upsert(self, *a, **kw):
            if self.fail:
                raise ConnectionError("simulated outage")
            return self._inner.upsert(*a, **kw)

        def __getattr__(self, item):
            return getattr(self._inner, item)

    flaky = Flaky(dest_client)
    rep = vm.run_migration(_opts(source_db, flaky, backup_dir=source_db["tmp"] / "b1"))
    assert not rep["ok"] and rep["exit_code"] == vm.EXIT_VERIFY_FAILED
    assert any(c["failed_batches"] for c in rep["collections"])
    flaky.fail = False
    rep2 = vm.run_migration(_opts(source_db, flaky, backup_dir=source_db["tmp"] / "b2"))
    assert rep2["ok"], rep2["errors"]


def test_locked_source_is_refused_before_any_write(source_db, dest_client) -> None:
    from qdrant_client import QdrantClient

    holder = QdrantClient(path=str(source_db["qdrant"]))  # e.g. a running backend in Local mode
    try:
        rep = vm.run_migration(_opts(source_db, dest_client, skip_backup=True))
        assert rep["exit_code"] == vm.EXIT_REFUSED
        assert "exclusively" in rep["errors"][0]
        assert dest_client.get_collections().collections == []
    finally:
        holder.close()


def test_missing_asset_references_and_thumbnails_fail_verification(source_db, dest_client) -> None:
    import sqlite3

    (source_db["root"] / "object-thumbnails" / "asset_a" / "000000003_01_car.jpg").unlink()
    con = sqlite3.connect(source_db["sqlite"])
    con.execute("DELETE FROM video_lab_assets WHERE id='asset_b'")
    con.commit()
    con.close()
    rep = vm.run_migration(_opts(source_db, dest_client))
    ref = rep["app_references"]
    assert ref["thumbnails_missing"]["object_crop"] == 1
    assert ref["sqlite"]["assets_missing_in_sqlite"] == ["asset_b"]
    assert not rep["ok"] and rep["exit_code"] == vm.EXIT_VERIFY_FAILED


def test_activation_only_after_successful_verification(source_db, dest_client) -> None:
    from qdrant_client.http import models as qm

    # break the destination so verification must fail
    dest_client.create_collection(
        source_db["scene"], vectors_config=qm.VectorParams(size=16, distance=qm.Distance.COSINE)
    )
    dest_client.upsert(
        source_db["scene"],
        points=[qm.PointStruct(id="22222222-2222-2222-2222-222222222222", vector=[0.2] * 16, payload={})],
    )
    rep = vm.run_migration(_opts(source_db, dest_client, activate=True))
    assert not rep["ok"]
    assert not (source_db["root"] / vc.PRIMARY_STATE_FILENAME).exists()


def test_rollback_preserves_server_data_and_restores_local(source_db, dest_client) -> None:
    from qdrant_client.http import models as qm

    mig = vm.run_migration(_opts(source_db, dest_client, activate=True))
    assert mig["ok"]
    # Data written to the Server AFTER the switch.
    dest_client.upsert(
        source_db["obj"],
        points=[
            qm.PointStruct(
                id="33333333-3333-3333-3333-333333333333",
                vector=[0.3] * 16,
                payload={"asset_id": "asset_new", "class_name": "car", "bbox_xyxy": [1, 1, 9, 9]},
            )
        ],
    )
    rb = vm.run_rollback(
        _opts(source_db, dest_client),
        apply_to_local=False,
        export_dir=source_db["tmp"] / "export",
        compare_backup=source_db["tmp"] / "backup",
    )
    assert rb["ok"], rb["errors"]
    assert rb["local_unchanged_vs_backup"] is True
    assert rb["server_only_points_total"] == 1
    lines = (source_db["tmp"] / "export" / f"{source_db['obj']}.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[0])["payload"]["asset_id"] == "asset_new"
    assert dest_client.count(source_db["obj"], exact=True).count == 31  # server untouched
    state = json.loads((source_db["root"] / vc.PRIMARY_STATE_FILENAME).read_text(encoding="utf-8"))
    assert state["primary"] == "local" and state["previous_primary"] == "server"

    # Full data rollback: reconcile Server-only points into Local as well.
    rb2 = vm.run_rollback(
        _opts(source_db, dest_client), apply_to_local=True, export_dir=source_db["tmp"] / "export2"
    )
    assert rb2["ok"] and rb2["applied_to_local"] == 1
    store = SemanticVectorStore(path=str(source_db["qdrant"]))
    try:
        assert store._client.count(source_db["obj"], exact=True).count == 31
    finally:
        store.close()


# ----------------------------------------------------------------------------- index status honesty
def test_failed_or_cancelled_jobs_are_never_presented_as_completed() -> None:
    from app.domain.semantic.indexer import resolve_index_status as r

    # vectors written before the job died are kept and shown as partial, with the reason
    assert r("completed", frames=5, objects=65, last_outcome="cancelled") == ("partial", "cancelled")
    assert r("completed", frames=2, objects=20, last_outcome="failed") == ("partial", "failed")
    assert r("stale", frames=3, objects=0, last_outcome="failed") == ("partial", "failed")
    # nothing written: plain failed / cancelled
    assert r("not_indexed", frames=0, objects=0, last_outcome="failed") == ("failed", None)
    assert r("not_indexed", frames=0, objects=0, last_outcome="cancelled") == ("cancelled", None)
    # a successful job (or no job history) keeps the existing semantics
    assert r("completed", frames=7, objects=97, last_outcome="completed") == ("completed", None)
    assert r("completed", frames=7, objects=97, last_outcome=None) == ("completed", None)
    assert r("stale", frames=7, objects=0, last_outcome=None) == ("stale", None)
    assert r("not_indexed", frames=0, objects=0, last_outcome=None) == ("not_indexed", None)
    # legacy rows: data present but live status says not_indexed
    assert r("not_indexed", frames=1, objects=0, last_outcome=None) == ("completed", None)
    # an active job always wins
    assert r("indexing", frames=5, objects=5, last_outcome="failed") == ("indexing", None)
    assert r("pending", frames=0, objects=0, last_outcome="cancelled") == ("pending", None)


@pytest.mark.asyncio
async def test_indexes_endpoint_reports_partial_from_persisted_state(
    client: AsyncClient, auth_headers: dict[str, str], semantic_flags, tmp_path
) -> None:
    """A persisted failed/cancelled row with kept vectors is listed as partial (survives restarts)."""
    from app.adapters.db import get_session_factory
    from app.adapters.models import Camera, SemanticIndexState, VideoLabAsset

    from app.domain.semantic.vector_store import get_vector_store

    store = get_vector_store()  # the app's own (embedded, isolated by _vdb_env) instance
    scene = store.ensure_collection(
        dim=8, model_id="google/siglip2-base-patch16-224", index_config_version="sem-v1"
    )
    store.upsert_frames(
        collection=scene,
        vectors=_unit(np.random.default_rng(1).normal(size=(2, 8))),
        payloads=[_scene_payload(i, "asset_p") for i in range(2)],
    )
    factory = get_session_factory()
    async with factory() as s:
        s.add(Camera(id="cam_p", name="p"))
        s.add(
            VideoLabAsset(
                id="asset_p", camera_id="cam_p", name_he="p", original_filename="p.mp4",
                stored_path=str(tmp_path / "p.mp4"), duration_sec=1.0, width=8, height=8, fps=25.0,
            )
        )
        await s.flush()
        s.add(SemanticIndexState(asset_id="asset_p", status="cancelled", indexed_frames=2))
        await s.commit()
    r = await client.get("/api/v1/semantic/indexes", headers=auth_headers)
    assert r.status_code == 200, r.text
    row = next(a for a in r.json() if a["id"] == "asset_p")
    assert row["index_status"] == "partial" and row["partial_reason"] == "cancelled"
    assert row["indexed_frames"] == 2  # vectors preserved
