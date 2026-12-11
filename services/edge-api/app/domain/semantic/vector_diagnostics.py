"""Runtime diagnostics for the vector database (no credentials, no fabricated values)."""

from __future__ import annotations

import threading
import time
from typing import Any

from app.domain.semantic import SEMANTIC_INDEX_CONFIG_VERSION, SEMANTIC_MODEL_ID
from app.domain.semantic.vector_config import (
    VectorDbConfigError,
    read_primary_state,
    resolve_vector_db_config,
    sanitize_url,
)
from app.domain.semantic.vector_store import (
    VectorStoreUnavailable,
    collection_name,
    get_vector_store,
    object_collection_name,
    peek_vector_store,
)


def quick_config_status() -> dict[str, Any]:
    """Configuration-only view (no I/O)."""
    try:
        cfg = resolve_vector_db_config()
    except VectorDbConfigError as exc:
        return {"mode": "invalid", "config_error": str(exc)}
    out = cfg.public_dict()
    state = read_primary_state()
    if state:
        out["primary_state"] = {
            k: state.get(k) for k in ("primary", "migrated_at", "local_preserved_path", "previous_primary")
        }
    return out


_health_clients: dict[str, Any] = {}
_health_lock = threading.Lock()


def _health_client(url: str) -> Any:
    """Shared keep-alive client for the liveness probe (a fresh httpx client costs ~150 ms)."""
    import httpx

    with _health_lock:
        c = _health_clients.get(url)
        if c is None:
            c = httpx.Client(base_url=url, timeout=1.5)
            _health_clients[url] = c
        return c


def vector_db_health(*, timeout_sec: float = 1.5) -> dict[str, Any]:
    """Cheap liveness for /health: config + bounded reachability probe, never raises."""
    cfg_status = quick_config_status()
    mode = cfg_status.get("mode")
    out: dict[str, Any] = {"mode": mode, "url": cfg_status.get("url"), "reachable": None}
    if mode == "server":
        try:
            t0 = time.perf_counter()
            r = _health_client(str(cfg_status["url"])).get("/readyz", timeout=timeout_sec)
            out["reachable"] = r.status_code == 200
            out["latency_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
        except Exception as exc:  # noqa: BLE001
            out["reachable"] = False
            out["error"] = f"{type(exc).__name__}"
    elif mode == "local":
        out["reachable"] = True
    return out


def vector_db_status(*, include_storage: bool = True) -> dict[str, Any]:
    """Full diagnostics for the Semantic Lab / status endpoint (blocking - run in a thread)."""
    out: dict[str, Any] = {"config": quick_config_status()}
    out["mode"] = out["config"].get("mode")
    out["connected"] = False
    out["connection_latency_ms"] = None
    out["last_error"] = None
    out["collections"] = {"names": [], "scene": None, "object": None}
    out["scene_vectors"] = None
    out["object_vectors"] = None
    out["storage"] = None
    if out["mode"] == "invalid":
        out["last_error"] = out["config"].get("config_error")
        return out
    try:
        store = get_vector_store()
    except Exception as exc:  # noqa: BLE001 - e.g. embedded Local locked by another process
        out["last_error"] = f"{type(exc).__name__}: {str(exc)[:240]}"
        return out

    ping = store.ping()
    out["connected"] = bool(ping["ok"])
    out["connection_latency_ms"] = ping["latency_ms"]
    out["collections"]["names"] = ping["collections"]
    snap = store.status_snapshot()
    # `last_error` describes the CURRENT state: it is empty while the Server answers. The most recent
    # historical failure stays visible under runtime.last_error_*.
    out["last_error"] = (ping.get("error") or snap.get("last_error")) if not ping["ok"] else None
    out["runtime"] = {
        k: snap[k]
        for k in ("last_ok_at", "last_error_at", "consecutive_failures", "retries_total", "failures_total")
    }
    out["runtime"]["last_error_text"] = snap.get("last_error")
    if store.mode == "server":
        out["server_version"] = store.server_version() if ping["ok"] else None
    if not ping["ok"]:
        out["message_he"] = (
            "מסד הווקטורים (Qdrant Server) אינו זמין. הפעילו אותו: "
            "docker compose -f infra/docker/docker-compose.qdrant.yml up -d "
            "(או services/edge-api/scripts/dev_edge_start.ps1)."
            if store.mode == "server"
            else "מסד הווקטורים המקומי אינו זמין."
        )
        return out

    scene_name = collection_name(
        model_id=SEMANTIC_MODEL_ID, index_config_version=SEMANTIC_INDEX_CONFIG_VERSION
    )
    obj_name = object_collection_name()
    try:
        scene = store.collection_summary(scene_name)
        obj = store.collection_summary(obj_name)
        out["collections"]["scene"] = scene
        out["collections"]["object"] = obj
        out["scene_vectors"] = scene["points_count"] if scene else 0
        out["object_vectors"] = obj["points_count"] if obj else 0
        if include_storage:
            out["storage"] = store.storage_report()
    except VectorStoreUnavailable as exc:
        out["connected"] = False
        out["last_error"] = str(exc)
    except Exception as exc:  # noqa: BLE001
        out["last_error"] = f"{type(exc).__name__}: {str(exc)[:240]}"
    return out


def cached_store_snapshot() -> dict[str, Any] | None:
    """Last known store health without any I/O (None when the store was never created)."""
    store = peek_vector_store()
    return store.status_snapshot() if store is not None else None


__all__ = [
    "cached_store_snapshot",
    "quick_config_status",
    "sanitize_url",
    "vector_db_health",
    "vector_db_status",
]
