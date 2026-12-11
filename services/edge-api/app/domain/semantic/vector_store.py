"""Persistent Qdrant vector store for frame/object embeddings.

Two backends behind one interface (Phase 3.1):

* ``server`` - dedicated, locally hosted Qdrant Server (default 127.0.0.1:6333), primary runtime store.
* ``local``  - embedded Qdrant under ``<semantic_root>/qdrant`` (unit tests, isolated experiments,
  explicit rollback). Exclusive-lock, single process.

The store never switches backend by itself. When the Server is unreachable the operation fails
with :class:`VectorStoreUnavailable` after a bounded number of retries; callers decide whether to
report an error (search), fail the job (indexing) or count a coverage gap (shared pipeline).
"""

from __future__ import annotations

import contextlib
import logging
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Iterator, Sequence, TypeVar
from uuid import uuid4

import numpy as np

from app.domain.semantic import (
    SEMANTIC_INDEX_CONFIG_VERSION,
    SEMANTIC_MODEL_ID,
    SEMANTIC_MODEL_REVISION,
    SEMANTIC_OBJECT_INDEX_VERSION,
)
from app.domain.semantic.vector_config import (
    VectorDbConfig,
    VectorDbConfigError,
    collection_suffix,
    resolve_vector_db_config,
    sanitize_url,
    validate_server_url,
)

logger = logging.getLogger(__name__)

_COLLECTION_PREFIX = "vl_sem_"
_OBJECT_COLLECTION_PREFIX = "vl_sem_obj_"

# Payload fields used in filters today (search/count/delete). Indexed on Server only.
SCENE_PAYLOAD_INDEX_FIELDS: tuple[str, ...] = ("asset_id",)
OBJECT_PAYLOAD_INDEX_FIELDS: tuple[str, ...] = ("asset_id", "class_name")

_UPSERT_CHUNK = 256
_FAIL_FAST_WINDOW_SEC = 5.0  # after >=2 consecutive failures, calls get a single attempt for this long
_ENSURE_TTL_SEC = 60.0

T = TypeVar("T")


class VectorStoreUnavailable(RuntimeError):
    """Qdrant Server could not be reached (after bounded retries) or timed out."""

    def __init__(self, message: str, *, operation: str | None = None) -> None:
        super().__init__(message)
        self.operation = operation


def collection_name(*, model_id: str, index_config_version: str) -> str:
    safe_model = model_id.replace("/", "_").replace("-", "_")[:48]
    safe_ver = index_config_version.replace("-", "_")
    return f"{_COLLECTION_PREFIX}{safe_model}_{safe_ver}{collection_suffix()}"


def object_collection_name(
    *,
    model_id: str = SEMANTIC_MODEL_ID,
    index_config_version: str = SEMANTIC_OBJECT_INDEX_VERSION,
) -> str:
    safe_model = model_id.replace("/", "_").replace("-", "_")[:48]
    safe_ver = index_config_version.replace("-", "_")
    return f"{_OBJECT_COLLECTION_PREFIX}{safe_model}_{safe_ver}{collection_suffix()}"


@dataclass(frozen=True, slots=True)
class FrameVectorRecord:
    point_id: str
    asset_id: str
    camera_id: str | None
    frame_index: int
    timestamp_ms: int
    width: int
    height: int
    thumbnail_rel: str
    model_id: str
    model_revision: str
    index_config_version: str
    sample_interval_sec: float
    score: float | None = None


@dataclass(frozen=True, slots=True)
class ObjectVectorRecord:
    point_id: str
    asset_id: str
    camera_id: str | None
    frame_index: int
    timestamp_ms: int
    class_name: str
    confidence: float
    bbox_xyxy: tuple[float, float, float, float]
    frame_width: int
    frame_height: int
    crop_width: int
    crop_height: int
    thumbnail_rel: str
    frame_thumbnail_rel: str
    model_id: str
    model_revision: str
    index_config_version: str
    sample_interval_sec: float
    score: float | None = None
    payload: dict[str, Any] | None = None
    vector: np.ndarray | None = None
    track_id: int | None = None


def is_transient_error(exc: BaseException) -> bool:
    """Connection-level failures that justify a bounded retry (Server mode only)."""
    try:
        import httpx
        from qdrant_client.http.exceptions import ResponseHandlingException, UnexpectedResponse
    except Exception:  # pragma: no cover - qdrant-client is a hard dependency of this module
        return isinstance(exc, (ConnectionError, TimeoutError))
    if isinstance(exc, (ResponseHandlingException, httpx.TransportError, ConnectionError, TimeoutError)):
        return True
    if isinstance(exc, UnexpectedResponse) and getattr(exc, "status_code", 0) in (502, 503, 504):
        return True
    return False


class SemanticVectorStore:
    """Qdrant client wrapper - embedded Local path or localhost Server."""

    def __init__(
        self,
        *,
        path: str | None = None,
        url: str | None = None,
        config: VectorDbConfig | None = None,
    ) -> None:
        try:
            from qdrant_client import QdrantClient
        except ImportError as exc:
            raise RuntimeError(
                "qdrant-client is required for semantic search. Install the [semantic] extra."
            ) from exc

        if config is None:
            if url is not None:
                base = resolve_vector_db_config(check_state_file=False)
                validate_server_url(url, allow_remote=_allow_remote())
                config = VectorDbConfig(
                    mode="server",
                    url=url,
                    api_key=base.api_key,
                    timeout_sec=base.timeout_sec,
                    max_attempts=base.max_attempts,
                    local_path=None,
                    collection_suffix=base.collection_suffix,
                    source="argument:url",
                )
            elif path is not None:
                base = resolve_vector_db_config(check_state_file=False)
                config = VectorDbConfig(
                    mode="local",
                    url=None,
                    api_key=None,
                    timeout_sec=base.timeout_sec,
                    max_attempts=1,
                    local_path=str(path),
                    collection_suffix=base.collection_suffix,
                    source="argument:path",
                )
            else:
                config = resolve_vector_db_config()
        self._config = config
        self._mode = config.mode
        self._url = config.url
        self._path = config.local_path if config.mode == "local" else None
        self._max_attempts = max(1, config.max_attempts) if config.mode == "server" else 1

        if self._mode == "server":
            # No network I/O here: a stopped Server must not prevent the API from starting.
            self._client = QdrantClient(
                url=self._url,
                api_key=config.api_key,
                timeout=int(config.timeout_sec),
                prefer_grpc=False,
                check_compatibility=False,
            )
        else:
            self._client = QdrantClient(path=self._path)

        # Embedded Local is not safe for parallel use; the Server client is (httpx pool).
        self._lock = threading.RLock()
        self._http: Any = None  # lazily created keep-alive client for REST-only endpoints
        self._http_lock = threading.Lock()
        self._ensure_lock = threading.Lock()
        self._ensured: dict[str, float] = {}

        self._diag_lock = threading.Lock()
        self._last_error: str | None = None
        self._last_error_at: float | None = None
        self._last_ok_at: float | None = None
        self._last_latency_ms: float | None = None
        self._consecutive_failures = 0
        self._retries_total = 0
        self._failures_total = 0

    # ------------------------------------------------------------------ properties
    @property
    def path(self) -> str | None:
        return self._path

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def url(self) -> str | None:
        return self._url

    @property
    def config(self) -> VectorDbConfig:
        return self._config

    @property
    def last_error(self) -> str | None:
        return self._last_error

    # ------------------------------------------------------------------ execution helpers
    def _guard(self) -> Any:
        return self._lock if self._mode == "local" else contextlib.nullcontext()

    def _note_ok(self, latency_ms: float) -> None:
        with self._diag_lock:
            self._last_ok_at = time.time()
            self._last_latency_ms = latency_ms
            self._consecutive_failures = 0

    def _note_failure(self, op: str, exc: BaseException) -> None:
        with self._diag_lock:
            self._last_error = f"{op}: {type(exc).__name__}: {str(exc)[:240]}"
            self._last_error_at = time.time()
            self._consecutive_failures += 1
            self._failures_total += 1

    def _call(self, op: str, fn: Callable[[], T], *, attempts: int | None = None) -> T:
        """Run one client operation. Server mode: bounded retry on transient connection errors."""
        max_attempts = self._max_attempts if attempts is None else max(1, attempts)
        if max_attempts > 1 and self._mode == "server":
            # Fail-fast while the Server is known to be down: repeated UI polling must not pay the
            # full retry budget on every call. A single attempt still detects recovery immediately.
            with self._diag_lock:
                recently_down = (
                    self._consecutive_failures >= 2
                    and self._last_error_at is not None
                    and time.time() - self._last_error_at < _FAIL_FAST_WINDOW_SEC
                )
            if recently_down:
                max_attempts = 1
        delay = 0.2
        last: BaseException | None = None
        for i in range(max_attempts):
            t0 = time.perf_counter()
            try:
                with self._guard():
                    result = fn()
                self._note_ok((time.perf_counter() - t0) * 1000.0)
                return result
            except Exception as exc:
                if self._mode == "server" and is_transient_error(exc):
                    last = exc
                    self._note_failure(op, exc)
                    if i + 1 < max_attempts:
                        with self._diag_lock:
                            self._retries_total += 1
                        time.sleep(delay)
                        delay = min(delay * 2.5, 2.0)
                        continue
                    break
                raise
        assert last is not None
        raise VectorStoreUnavailable(
            f"Qdrant Server {sanitize_url(self._url)} unavailable during '{op}' "
            f"after {max_attempts} attempt(s): {type(last).__name__}",
            operation=op,
        ) from last

    # ------------------------------------------------------------------ diagnostics
    def ping(self) -> dict[str, Any]:
        """Single-attempt connectivity probe (no retries, never raises)."""
        t0 = time.perf_counter()
        try:
            names = self._call("ping", lambda: [c.name for c in self._client.get_collections().collections], attempts=1)
            return {
                "ok": True,
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                "collections": sorted(names),
                "error": None,
            }
        except Exception as exc:  # noqa: BLE001
            if not isinstance(exc, VectorStoreUnavailable):
                self._note_failure("ping", exc)
            return {
                "ok": False,
                "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
                "collections": [],
                "error": f"{type(exc).__name__}: {str(exc)[:240]}",
            }

    def status_snapshot(self) -> dict[str, Any]:
        """Cached health info - performs no I/O."""
        with self._diag_lock:
            return {
                "mode": self._mode,
                "url": sanitize_url(self._url),
                "local_path": self._path,
                "last_error": self._last_error,
                "last_error_at": self._last_error_at,
                "last_ok_at": self._last_ok_at,
                "last_latency_ms": self._last_latency_ms,
                "consecutive_failures": self._consecutive_failures,
                "retries_total": self._retries_total,
                "failures_total": self._failures_total,
            }

    def _http_get(self, path: str, *, params: dict[str, Any] | None = None, timeout: float = 3.0) -> Any:
        """GET on the Server REST API through a shared keep-alive client.

        ``httpx.get`` builds a new client (and TLS context) per call, which costs ~150 ms on Windows.
        """
        import httpx

        with self._http_lock:
            if self._http is None:
                headers = {"api-key": self._config.api_key} if self._config.api_key else {}
                self._http = httpx.Client(base_url=self._url, headers=headers, timeout=timeout)
            client = self._http
        return client.get(path, params=params, timeout=timeout)

    def server_version(self) -> str | None:
        if self._mode != "server":
            return None
        try:
            r = self._http_get("/", timeout=3.0)
            return str(r.json().get("version"))
        except Exception:
            return None

    def list_collection_names(self) -> list[str]:
        return sorted(
            self._call("list_collections", lambda: [c.name for c in self._client.get_collections().collections])
        )

    def collection_summary(self, name: str) -> dict[str, Any] | None:
        """Schema + counts for one collection (None when it does not exist)."""
        if name not in self.list_collection_names():
            return None
        info = self._call("get_collection", lambda: self._client.get_collection(name))
        vp = info.config.params.vectors
        if isinstance(vp, dict):  # named vectors - not used by VisionLayer, report first
            vp = next(iter(vp.values()))
        schema = getattr(info, "payload_schema", None) or {}
        return {
            "name": name,
            "points_count": int(info.points_count or 0),
            "vectors_count": int(getattr(info, "vectors_count", None) or info.points_count or 0),
            "segments_count": int(getattr(info, "segments_count", 0) or 0),
            "status": str(getattr(info.status, "value", info.status)),
            "vector_size": int(vp.size),
            "distance": str(getattr(vp.distance, "value", vp.distance)),
            "datatype": str(getattr(getattr(vp, "datatype", None), "value", getattr(vp, "datatype", None)) or "float32"),
            "on_disk": getattr(vp, "on_disk", None),
            "payload_indexes": sorted(schema.keys()) if hasattr(schema, "keys") else [],
        }

    def server_storage_telemetry(self) -> dict[str, Any]:
        """Logical data bytes per collection from the Server's own telemetry.

        Qdrant v1.13 reports ``vectors_size_bytes`` / ``payloads_size_bytes`` per segment but leaves
        ``disk_usage_bytes`` at 0, so true on-disk size (WAL, indexes, deleted-not-compacted data)
        is NOT available through the API. Callers must label this value accordingly.
        """
        def _fetch() -> dict[str, Any]:
            r = self._http_get(
                "/telemetry",
                params={"details_level": 4},
                timeout=min(10.0, self._config.timeout_sec),
            )
            r.raise_for_status()
            return r.json()

        body = self._call("telemetry", _fetch)
        out: dict[str, Any] = {}
        cols = ((body.get("result") or {}).get("collections") or {}).get("collections") or []
        for c in cols:
            vec = pay = pts = 0
            for shard in c.get("shards") or []:
                for seg in ((shard.get("local") or {}).get("segments")) or []:
                    info = seg.get("info") or {}
                    vec += int(info.get("vectors_size_bytes") or 0)
                    pay += int(info.get("payloads_size_bytes") or 0)
                    pts += int(info.get("num_points") or 0)
            out[str(c.get("id"))] = {
                "vectors_bytes": vec,
                "payload_bytes": pay,
                "data_bytes": vec + pay,
                "points_in_segments": pts,
            }
        return out

    def storage_report(self) -> dict[str, Any]:
        """Per-collection storage with an explicit measurement source (never fabricated)."""
        if self._mode == "local":
            per = self.collection_storage_bytes()
            return {
                "source": "local_directory_scan",
                "kind": "on_disk_bytes",
                "per_collection_bytes": per,
                "total_bytes": self.storage_size_bytes(),
                "available": True,
                "note": "File sizes under the embedded Local Qdrant directory.",
            }
        try:
            tel = self.server_storage_telemetry()
        except Exception as exc:  # noqa: BLE001
            return {
                "source": "qdrant_server_telemetry",
                "kind": "logical_data_bytes",
                "per_collection_bytes": {},
                "total_bytes": None,
                "available": False,
                "note": f"Server telemetry unavailable: {type(exc).__name__}",
            }
        per = {k: v["data_bytes"] for k, v in tel.items()}
        return {
            "source": "qdrant_server_telemetry",
            "kind": "logical_data_bytes",
            "per_collection_bytes": per,
            "per_collection_detail": tel,
            "total_bytes": sum(per.values()),
            "available": True,
            "on_disk_bytes_available": False,
            "note": (
                "Logical vector+payload bytes reported by Qdrant Server. True volume size "
                "(WAL/index/uncompacted deletes) is not exposed by the API; measure it "
                "administratively with scripts/qdrant_server_disk_usage.ps1."
            ),
        }

    # ------------------------------------------------------------------ collections
    def _ensure_payload_indexes(self, name: str, fields: Sequence[str]) -> None:
        """Keyword payload indexes for filter fields (Server only; no effect in Local)."""
        if self._mode != "server" or not fields:
            return
        from qdrant_client.http import models as qm

        info = self._call("get_collection", lambda: self._client.get_collection(name))
        existing = set((getattr(info, "payload_schema", None) or {}).keys())
        for field in fields:
            if field in existing:
                continue
            self._call(
                "create_payload_index",
                lambda f=field: self._client.create_payload_index(
                    collection_name=name,
                    field_name=f,
                    field_schema=qm.PayloadSchemaType.KEYWORD,
                    wait=True,
                ),
            )
            logger.info("semantic_payload_index_created collection=%s field=%s", name, field)

    def _ensure_named_collection(
        self, *, name: str, dim: int, index_fields: Sequence[str] = ()
    ) -> str:
        from qdrant_client.http import models as qm
        from qdrant_client.http.exceptions import UnexpectedResponse

        key = f"{name}:{int(dim)}"
        now = time.monotonic()
        if self._ensured.get(key, 0.0) > now:
            return name
        with self._ensure_lock:
            existing = {c.name for c in self._call("get_collections", lambda: self._client.get_collections().collections)}
            if name not in existing:
                try:
                    self._call(
                        "create_collection",
                        lambda: self._client.create_collection(
                            collection_name=name,
                            vectors_config=qm.VectorParams(size=int(dim), distance=qm.Distance.COSINE),
                        ),
                    )
                    logger.info("semantic_collection_created name=%s dim=%s", name, dim)
                except UnexpectedResponse as exc:
                    if getattr(exc, "status_code", 0) != 409:  # created concurrently elsewhere
                        raise
            else:
                info = self._call("get_collection", lambda: self._client.get_collection(name))
                size = info.config.params.vectors.size  # type: ignore[union-attr]
                if int(size) != int(dim):
                    raise RuntimeError(
                        f"Collection {name} has dim={size} but model provides dim={dim}. "
                        "Use a new index_config_version or delete the incompatible collection."
                    )
            self._ensure_payload_indexes(name, index_fields)
            self._ensured[key] = now + _ENSURE_TTL_SEC
        return name

    def ensure_collection(self, *, dim: int, model_id: str, index_config_version: str) -> str:
        name = collection_name(model_id=model_id, index_config_version=index_config_version)
        return self._ensure_named_collection(name=name, dim=dim, index_fields=SCENE_PAYLOAD_INDEX_FIELDS)

    def ensure_object_collection(
        self,
        *,
        dim: int,
        model_id: str = SEMANTIC_MODEL_ID,
        index_config_version: str = SEMANTIC_OBJECT_INDEX_VERSION,
    ) -> str:
        name = object_collection_name(model_id=model_id, index_config_version=index_config_version)
        return self._ensure_named_collection(name=name, dim=dim, index_fields=OBJECT_PAYLOAD_INDEX_FIELDS)

    def _asset_filter(self, asset_id: str) -> Any:
        from qdrant_client.http import models as qm

        return qm.Filter(must=[qm.FieldCondition(key="asset_id", match=qm.MatchValue(value=asset_id))])

    def _delete_asset_from_collection(self, *, name: str, asset_id: str) -> int:
        from qdrant_client.http import models as qm

        existing = {c.name for c in self._call("get_collections", lambda: self._client.get_collections().collections)}
        if name not in existing:
            return 0
        flt = self._asset_filter(asset_id)
        before = self._call(
            "count",
            lambda: self._client.count(collection_name=name, count_filter=flt, exact=True).count,
        )
        self._call(
            "delete",
            lambda: self._client.delete(
                collection_name=name,
                points_selector=qm.FilterSelector(filter=flt),
                wait=True,
            ),
        )
        return int(before)

    def delete_asset_vectors(
        self,
        *,
        asset_id: str,
        model_id: str = SEMANTIC_MODEL_ID,
        index_config_version: str = SEMANTIC_INDEX_CONFIG_VERSION,
    ) -> int:
        name = collection_name(model_id=model_id, index_config_version=index_config_version)
        return self._delete_asset_from_collection(name=name, asset_id=asset_id)

    def delete_asset_object_vectors(
        self,
        *,
        asset_id: str,
        model_id: str = SEMANTIC_MODEL_ID,
        index_config_version: str = SEMANTIC_OBJECT_INDEX_VERSION,
    ) -> int:
        name = object_collection_name(model_id=model_id, index_config_version=index_config_version)
        return self._delete_asset_from_collection(name=name, asset_id=asset_id)

    # ------------------------------------------------------------------ writes
    def _upsert(self, *, collection: str, vectors: np.ndarray, payloads: Sequence[dict[str, Any]]) -> list[str]:
        from qdrant_client.http import models as qm

        if len(vectors) != len(payloads):
            raise ValueError("vectors/payloads length mismatch")
        if len(vectors) == 0:
            return []
        # Ids are generated once, so a retried chunk re-upserts identical points (idempotent).
        ids = [str(uuid4()) for _ in payloads]
        points = [
            qm.PointStruct(
                id=pid,
                vector=vectors[i].astype(np.float32).tolist(),
                payload={**payloads[i], "point_id": pid},
            )
            for i, pid in enumerate(ids)
        ]
        for start in range(0, len(points), _UPSERT_CHUNK):
            chunk = points[start : start + _UPSERT_CHUNK]
            self._call(
                "upsert",
                lambda c=chunk: self._client.upsert(collection_name=collection, points=c, wait=True),
            )
        return ids

    def upsert_frames(
        self,
        *,
        collection: str,
        vectors: np.ndarray,
        payloads: Sequence[dict[str, Any]],
    ) -> list[str]:
        return self._upsert(collection=collection, vectors=vectors, payloads=payloads)

    def upsert_objects(
        self,
        *,
        collection: str,
        vectors: np.ndarray,
        payloads: Sequence[dict[str, Any]],
    ) -> list[str]:
        return self._upsert(collection=collection, vectors=vectors, payloads=payloads)

    # ------------------------------------------------------------------ reads
    def _query(
        self,
        *,
        collection: str,
        query_vector: np.ndarray,
        limit: int,
        qfilter: Any,
        with_vectors: bool = False,
    ) -> list[Any]:
        q = query_vector.astype(np.float32).tolist()

        def _do() -> list[Any]:
            try:
                resp = self._client.query_points(
                    collection_name=collection,
                    query=q,
                    query_filter=qfilter,
                    limit=int(limit),
                    with_payload=True,
                    with_vectors=with_vectors,
                )
                return list(resp.points)
            except AttributeError:
                return list(
                    self._client.search(
                        collection_name=collection,
                        query_vector=q,
                        query_filter=qfilter,
                        limit=int(limit),
                        with_payload=True,
                        with_vectors=with_vectors,
                    )
                )

        return self._call("search", _do)

    def search(
        self,
        *,
        collection: str,
        query_vector: np.ndarray,
        limit: int = 20,
        asset_ids: Sequence[str] | None = None,
    ) -> list[FrameVectorRecord]:
        from qdrant_client.http import models as qm

        qfilter = None
        if asset_ids:
            qfilter = qm.Filter(
                must=[
                    qm.FieldCondition(
                        key="asset_id",
                        match=qm.MatchAny(any=list(asset_ids)),
                    )
                ]
            )
        hits = self._query(
            collection=collection, query_vector=query_vector, limit=limit, qfilter=qfilter
        )
        out: list[FrameVectorRecord] = []
        for h in hits:
            p = h.payload or {}
            out.append(
                FrameVectorRecord(
                    point_id=str(p.get("point_id") or h.id),
                    asset_id=str(p.get("asset_id") or ""),
                    camera_id=p.get("camera_id"),
                    frame_index=int(p.get("frame_index") or 0),
                    timestamp_ms=int(p.get("timestamp_ms") or 0),
                    width=int(p.get("width") or 0),
                    height=int(p.get("height") or 0),
                    thumbnail_rel=str(p.get("thumbnail_rel") or ""),
                    model_id=str(p.get("model_id") or SEMANTIC_MODEL_ID),
                    model_revision=str(p.get("model_revision") or SEMANTIC_MODEL_REVISION),
                    index_config_version=str(
                        p.get("index_config_version") or SEMANTIC_INDEX_CONFIG_VERSION
                    ),
                    sample_interval_sec=float(p.get("sample_interval_sec") or 1.0),
                    score=float(h.score) if h.score is not None else None,
                )
            )
        return out

    def search_objects(
        self,
        *,
        collection: str,
        query_vector: np.ndarray,
        limit: int = 20,
        asset_ids: Sequence[str] | None = None,
        class_names: Sequence[str] | None = None,
        with_vectors: bool = False,
    ) -> list[ObjectVectorRecord]:
        from qdrant_client.http import models as qm

        must: list[Any] = []
        if asset_ids:
            must.append(
                qm.FieldCondition(key="asset_id", match=qm.MatchAny(any=list(asset_ids)))
            )
        if class_names:
            must.append(
                qm.FieldCondition(
                    key="class_name", match=qm.MatchAny(any=list(class_names))
                )
            )
        qfilter = qm.Filter(must=must) if must else None
        hits = self._query(
            collection=collection,
            query_vector=query_vector,
            limit=limit,
            qfilter=qfilter,
            with_vectors=with_vectors,
        )
        out: list[ObjectVectorRecord] = []
        for h in hits:
            p = h.payload or {}
            bbox = p.get("bbox_xyxy") or [0, 0, 0, 0]
            vec = None
            if with_vectors:
                raw = getattr(h, "vector", None)
                if isinstance(raw, dict):
                    raw = next(iter(raw.values()), None)
                if raw is not None:
                    vec = np.asarray(raw, dtype=np.float32).reshape(-1)
            track_raw = p.get("track_id")
            track_id = int(track_raw) if track_raw is not None else None
            out.append(
                ObjectVectorRecord(
                    point_id=str(p.get("point_id") or h.id),
                    asset_id=str(p.get("asset_id") or ""),
                    camera_id=p.get("camera_id"),
                    frame_index=int(p.get("frame_index") or 0),
                    timestamp_ms=int(p.get("timestamp_ms") or 0),
                    class_name=str(p.get("class_name") or ""),
                    confidence=float(p.get("confidence") or 0.0),
                    bbox_xyxy=(
                        float(bbox[0]),
                        float(bbox[1]),
                        float(bbox[2]),
                        float(bbox[3]),
                    ),
                    frame_width=int(p.get("frame_width") or p.get("width") or 0),
                    frame_height=int(p.get("frame_height") or p.get("height") or 0),
                    crop_width=int(p.get("crop_width") or 0),
                    crop_height=int(p.get("crop_height") or 0),
                    thumbnail_rel=str(p.get("thumbnail_rel") or ""),
                    frame_thumbnail_rel=str(p.get("frame_thumbnail_rel") or ""),
                    model_id=str(p.get("model_id") or SEMANTIC_MODEL_ID),
                    model_revision=str(p.get("model_revision") or SEMANTIC_MODEL_REVISION),
                    index_config_version=str(
                        p.get("index_config_version") or SEMANTIC_OBJECT_INDEX_VERSION
                    ),
                    sample_interval_sec=float(p.get("sample_interval_sec") or 1.0),
                    score=float(h.score) if h.score is not None else None,
                    payload=dict(p),
                    vector=vec,
                    track_id=track_id,
                )
            )
        return out

    # ------------------------------------------------------------------ storage (Local only)
    def collection_storage_bytes(self) -> dict[str, int]:
        """Per-collection logical file sizes.

        Local: directory scan of THIS store's path. Server: Qdrant telemetry (logical bytes) -
        never the old Local directory.
        """
        if self._mode == "server":
            try:
                return {k: v["data_bytes"] for k, v in self.server_storage_telemetry().items()}
            except Exception:
                return {}
        from pathlib import Path

        root = Path(self._path or "")
        out: dict[str, int] = {}
        coll_root = root / "collection"
        if not coll_root.is_dir():
            return out
        for d in coll_root.iterdir():
            if not d.is_dir():
                continue
            total = 0
            for p in d.rglob("*"):
                if p.is_file():
                    try:
                        total += p.stat().st_size
                    except OSError:
                        pass
            out[d.name] = total
        return out

    def storage_size_bytes(self) -> int:
        """Local: bytes on disk. Server: logical data bytes (see storage_report for the label)."""
        if self._mode == "server":
            return sum(self.collection_storage_bytes().values())
        from pathlib import Path

        root = Path(self._path or "")
        total = 0
        if not root.exists():
            return 0
        for p in root.rglob("*"):
            if p.is_file():
                try:
                    total += p.stat().st_size
                except OSError:
                    pass
        return total

    # ------------------------------------------------------------------ counts
    def count_frames(
        self,
        *,
        model_id: str = SEMANTIC_MODEL_ID,
        index_config_version: str = SEMANTIC_INDEX_CONFIG_VERSION,
        asset_id: str | None = None,
    ) -> int:
        name = collection_name(model_id=model_id, index_config_version=index_config_version)
        return self._count(name=name, asset_id=asset_id)

    def count_objects(
        self,
        *,
        model_id: str = SEMANTIC_MODEL_ID,
        index_config_version: str = SEMANTIC_OBJECT_INDEX_VERSION,
        asset_id: str | None = None,
        class_name: str | None = None,
    ) -> int:
        name = object_collection_name(model_id=model_id, index_config_version=index_config_version)
        return self._count(name=name, asset_id=asset_id, class_name=class_name)

    def _count(
        self, *, name: str, asset_id: str | None = None, class_name: str | None = None
    ) -> int:
        from qdrant_client.http import models as qm

        existing = {c.name for c in self._call("get_collections", lambda: self._client.get_collections().collections)}
        if name not in existing:
            return 0
        must = []
        if asset_id:
            must.append(qm.FieldCondition(key="asset_id", match=qm.MatchValue(value=asset_id)))
        if class_name:
            must.append(qm.FieldCondition(key="class_name", match=qm.MatchValue(value=class_name)))
        if must:
            flt = qm.Filter(must=must)
            return int(
                self._call(
                    "count",
                    lambda: self._client.count(collection_name=name, count_filter=flt, exact=True).count,
                )
            )
        return int(self._call("count", lambda: self._client.count(collection_name=name, exact=True).count))

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self._client.close()
        with contextlib.suppress(Exception):
            if self._http is not None:
                self._http.close()
                self._http = None


def _allow_remote() -> bool:
    import os

    return str(os.environ.get("VL_QDRANT_ALLOW_REMOTE", "")).strip().lower() in {"1", "true", "yes", "on"}


_store: SemanticVectorStore | None = None
_store_lock = threading.Lock()


def get_vector_store() -> SemanticVectorStore:
    global _store
    with _store_lock:
        if _store is None:
            _store = SemanticVectorStore()
        return _store


def peek_vector_store() -> SemanticVectorStore | None:
    """Return the singleton if already created (never instantiates)."""
    return _store


def vector_store_mode() -> str:
    store = get_vector_store()
    return getattr(store, "mode", "local")


def reset_vector_store() -> None:
    """Close the client (releases the embedded Local lock; closes Server connections)."""
    global _store
    with _store_lock:
        if _store is not None:
            try:
                _store._client.close()
            except Exception:
                pass
            _store = None


__all__ = [
    "FrameVectorRecord",
    "ObjectVectorRecord",
    "SemanticVectorStore",
    "VectorDbConfigError",
    "VectorStoreUnavailable",
    "collection_name",
    "get_vector_store",
    "object_collection_name",
    "peek_vector_store",
    "reset_vector_store",
    "vector_store_mode",
]
