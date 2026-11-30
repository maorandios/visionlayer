"""Persistent local Qdrant vector store for frame embeddings."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Any, Sequence
from uuid import uuid4

import numpy as np

from app.domain.semantic import (
    SEMANTIC_INDEX_CONFIG_VERSION,
    SEMANTIC_MODEL_ID,
    SEMANTIC_MODEL_REVISION,
    SEMANTIC_OBJECT_INDEX_VERSION,
)
from app.domain.semantic.paths import qdrant_path

logger = logging.getLogger(__name__)

_COLLECTION_PREFIX = "vl_sem_"
_OBJECT_COLLECTION_PREFIX = "vl_sem_obj_"


def collection_name(*, model_id: str, index_config_version: str) -> str:
    safe_model = model_id.replace("/", "_").replace("-", "_")[:48]
    safe_ver = index_config_version.replace("-", "_")
    return f"{_COLLECTION_PREFIX}{safe_model}_{safe_ver}"


def object_collection_name(
    *,
    model_id: str = SEMANTIC_MODEL_ID,
    index_config_version: str = SEMANTIC_OBJECT_INDEX_VERSION,
) -> str:
    safe_model = model_id.replace("/", "_").replace("-", "_")[:48]
    safe_ver = index_config_version.replace("-", "_")
    return f"{_OBJECT_COLLECTION_PREFIX}{safe_model}_{safe_ver}"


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


class SemanticVectorStore:
    """Qdrant embedded (local path) client — no Docker/server required."""

    def __init__(self, *, path: str | None = None) -> None:
        try:
            from qdrant_client import QdrantClient
        except ImportError as exc:
            raise RuntimeError(
                "qdrant-client is required for semantic search. Install the [semantic] extra."
            ) from exc
        self._path = path or str(qdrant_path())
        self._client = QdrantClient(path=self._path)
        self._lock = threading.Lock()

    @property
    def path(self) -> str:
        return self._path

    def _ensure_named_collection(self, *, name: str, dim: int) -> str:
        from qdrant_client.http import models as qm

        with self._lock:
            existing = {c.name for c in self._client.get_collections().collections}
            if name not in existing:
                self._client.create_collection(
                    collection_name=name,
                    vectors_config=qm.VectorParams(size=int(dim), distance=qm.Distance.COSINE),
                )
                logger.info("semantic_collection_created name=%s dim=%s", name, dim)
            else:
                info = self._client.get_collection(name)
                size = info.config.params.vectors.size  # type: ignore[union-attr]
                if int(size) != int(dim):
                    raise RuntimeError(
                        f"Collection {name} has dim={size} but model provides dim={dim}. "
                        "Use a new index_config_version or delete the incompatible collection."
                    )
        return name

    def ensure_collection(self, *, dim: int, model_id: str, index_config_version: str) -> str:
        name = collection_name(model_id=model_id, index_config_version=index_config_version)
        return self._ensure_named_collection(name=name, dim=dim)

    def ensure_object_collection(
        self,
        *,
        dim: int,
        model_id: str = SEMANTIC_MODEL_ID,
        index_config_version: str = SEMANTIC_OBJECT_INDEX_VERSION,
    ) -> str:
        name = object_collection_name(
            model_id=model_id, index_config_version=index_config_version
        )
        return self._ensure_named_collection(name=name, dim=dim)

    def _delete_asset_from_collection(self, *, name: str, asset_id: str) -> int:
        from qdrant_client.http import models as qm

        with self._lock:
            existing = {c.name for c in self._client.get_collections().collections}
            if name not in existing:
                return 0
            before = self._client.count(
                collection_name=name,
                count_filter=qm.Filter(
                    must=[qm.FieldCondition(key="asset_id", match=qm.MatchValue(value=asset_id))]
                ),
                exact=True,
            ).count
            self._client.delete(
                collection_name=name,
                points_selector=qm.FilterSelector(
                    filter=qm.Filter(
                        must=[
                            qm.FieldCondition(key="asset_id", match=qm.MatchValue(value=asset_id))
                        ]
                    )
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
        name = object_collection_name(
            model_id=model_id, index_config_version=index_config_version
        )
        return self._delete_asset_from_collection(name=name, asset_id=asset_id)

    def _upsert(self, *, collection: str, vectors: np.ndarray, payloads: Sequence[dict[str, Any]]) -> list[str]:
        from qdrant_client.http import models as qm

        if len(vectors) != len(payloads):
            raise ValueError("vectors/payloads length mismatch")
        if len(vectors) == 0:
            return []
        ids = [str(uuid4()) for _ in payloads]
        points = [
            qm.PointStruct(
                id=pid,
                vector=vectors[i].astype(np.float32).tolist(),
                payload={**payloads[i], "point_id": pid},
            )
            for i, pid in enumerate(ids)
        ]
        with self._lock:
            self._client.upsert(collection_name=collection, points=points, wait=True)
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

    def _query(
        self,
        *,
        collection: str,
        query_vector: np.ndarray,
        limit: int,
        qfilter: Any,
    ) -> list[Any]:
        q = query_vector.astype(np.float32).tolist()
        with self._lock:
            try:
                resp = self._client.query_points(
                    collection_name=collection,
                    query=q,
                    query_filter=qfilter,
                    limit=int(limit),
                    with_payload=True,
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
                    )
                )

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
            collection=collection, query_vector=query_vector, limit=limit, qfilter=qfilter
        )
        out: list[ObjectVectorRecord] = []
        for h in hits:
            p = h.payload or {}
            bbox = p.get("bbox_xyxy") or [0, 0, 0, 0]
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
                )
            )
        return out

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
        name = object_collection_name(
            model_id=model_id, index_config_version=index_config_version
        )
        return self._count(name=name, asset_id=asset_id, class_name=class_name)

    def _count(
        self, *, name: str, asset_id: str | None = None, class_name: str | None = None
    ) -> int:
        from qdrant_client.http import models as qm

        with self._lock:
            existing = {c.name for c in self._client.get_collections().collections}
            if name not in existing:
                return 0
            must = []
            if asset_id:
                must.append(
                    qm.FieldCondition(key="asset_id", match=qm.MatchValue(value=asset_id))
                )
            if class_name:
                must.append(
                    qm.FieldCondition(
                        key="class_name", match=qm.MatchValue(value=class_name)
                    )
                )
            if must:
                return int(
                    self._client.count(
                        collection_name=name,
                        count_filter=qm.Filter(must=must),
                        exact=True,
                    ).count
                )
            return int(self._client.count(collection_name=name, exact=True).count)

    def storage_size_bytes(self) -> int:
        root = qdrant_path()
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


_store: SemanticVectorStore | None = None
_store_lock = threading.Lock()


def get_vector_store() -> SemanticVectorStore:
    global _store
    with _store_lock:
        if _store is None:
            _store = SemanticVectorStore()
        return _store


def reset_vector_store() -> None:
    """Close embedded Qdrant client so persistence can be re-verified after reopen."""
    global _store
    with _store_lock:
        if _store is not None:
            try:
                _store._client.close()
            except Exception:
                pass
            _store = None
