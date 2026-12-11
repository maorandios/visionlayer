"""Semantic consumer for shared frame packets — no second YOLOX on the same session."""

from __future__ import annotations

import logging
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from app.domain.semantic import (
    COLOR_HSV_PAYLOAD_VERSION,
    DEFAULT_INDEX_POLICY,
    DEFAULT_SAMPLE_INTERVAL_SEC,
    SEMANTIC_INDEX_CONFIG_VERSION,
    SEMANTIC_OBJECT_INDEX_VERSION,
)
from app.domain.semantic.color_attr import analyze_crop_color_hsv
from app.domain.semantic.crops import extract_object_crop
from app.domain.semantic.embeddings import get_embedding_provider
from app.domain.semantic.index_policy import (
    EfficientObjectGate,
    compact_hsv_scores,
    downscale_gray,
    scene_change_score,
)
from app.domain.semantic.paths import object_thumbnails_dir, thumbnails_dir
from app.domain.semantic.resource_guards import indexing_allowed
from app.domain.semantic.sampler import write_thumbnail
from app.domain.semantic.vector_store import VectorStoreUnavailable, get_vector_store

logger = logging.getLogger(__name__)

# Bounded queue — when full, optional semantic work is deferred (coverage gap recorded).
_DEFAULT_QUEUE = 32


@dataclass
class SharedSemanticConsumer:
    asset_id: str
    camera_id: str | None
    session_id: str
    index_policy: str = DEFAULT_INDEX_POLICY
    sample_interval_sec: float = DEFAULT_SAMPLE_INTERVAL_SEC
    execution_provider: str = "auto"
    mock: bool = False
    max_queue: int = _DEFAULT_QUEUE
    counters: Any | None = None
    stored_scenes: int = 0
    stored_objects: int = 0
    coverage_gaps: int = 0
    last_error: str | None = None
    _q: queue.Queue | None = field(default=None, init=False, repr=False)
    _thread: threading.Thread | None = None
    _stop: threading.Event = field(default_factory=threading.Event)
    _last_scene_ts: float = -1e9
    _prev_gray: Any = None
    _gate: EfficientObjectGate = field(default_factory=EfficientObjectGate)

    def __post_init__(self) -> None:
        self._q = queue.Queue(maxsize=max(1, int(self.max_queue)))

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, name=f"sem-shared-{self.session_id[:8]}", daemon=True
        )
        self._thread.start()

    def submit_frame(
        self,
        *,
        frame_index: int,
        timestamp_sec: float,
        width: int,
        height: int,
        image_bgr: Any,
        detections: list[dict[str, Any]],
    ) -> bool:
        """Return False if queue full (rules path must not block)."""
        item = {
            "frame_index": frame_index,
            "timestamp_sec": timestamp_sec,
            "width": width,
            "height": height,
            "image_bgr": image_bgr.copy() if image_bgr is not None else None,
            "detections": list(detections),
        }
        assert self._q is not None
        try:
            self._q.put_nowait(item)
            return True
        except queue.Full:
            self.coverage_gaps += 1
            if self.counters is not None:
                self.counters.semantic_queue_drops += 1
                self.counters.semantic_coverage_gaps += 1
            return False

    def stop(self, *, timeout: float = 30.0) -> None:
        self._stop.set()
        assert self._q is not None
        try:
            self._q.put_nowait(None)
        except queue.Full:
            pass
        if self._thread:
            self._thread.join(timeout=timeout)

    def _record_gap(self, reason: str) -> None:
        """A frame the semantic side could not index (rules/detection are unaffected)."""
        self.coverage_gaps += 1
        self.last_error = reason
        if self.counters is not None:
            self.counters.semantic_coverage_gaps += 1

    def _init_resources(self) -> dict[str, Any]:
        """Embedding provider + vector collections. Raises on failure (e.g. Qdrant Server down)."""
        provider = get_embedding_provider(
            execution_provider=self.execution_provider, mock=self.mock
        )
        store = get_vector_store()
        scene_coll = store.ensure_collection(
            dim=provider.dim,
            model_id=provider.model_id,
            index_config_version=SEMANTIC_INDEX_CONFIG_VERSION,
        )
        obj_coll = store.ensure_object_collection(
            dim=provider.dim,
            model_id=provider.model_id,
            index_config_version=SEMANTIC_OBJECT_INDEX_VERSION,
        )
        info = provider.device_info()
        return {
            "provider": provider,
            "store": store,
            "scene_coll": scene_coll,
            "obj_coll": obj_coll,
            "thumb_root": thumbnails_dir(self.asset_id),
            "obj_thumb_root": object_thumbnails_dir(self.asset_id),
            "model_id": str(info.get("model_id") or provider.model_id),
            "model_revision": str(info.get("model_revision") or ""),
        }

    def _run(self) -> None:
        ok, reason = indexing_allowed()
        if not ok and not self.mock:
            logger.warning("shared_semantic_deferred reason=%s", reason)
            self.coverage_gaps += 1
            return
        res: dict[str, Any] | None = None
        next_init_retry = 0.0
        try:
            res = self._init_resources()
        except Exception as exc:  # noqa: BLE001
            # Vector DB down (or any init failure): detection/rules continue; frames are counted as
            # coverage gaps and init is retried (bounded: every 10 s) so a restarted Server recovers.
            self.last_error = f"init: {type(exc).__name__}: {str(exc)[:160]}"
            logger.warning("shared_semantic_init_failed: %s", self.last_error)
            next_init_retry = time.monotonic() + 10.0

        assert self._q is not None
        while not self._stop.is_set():
            try:
                item = self._q.get(timeout=0.25)
            except queue.Empty:
                continue
            if item is None:
                break
            if res is None:
                if time.monotonic() >= next_init_retry:
                    try:
                        res = self._init_resources()
                        self.last_error = None
                        logger.info("shared_semantic_init_recovered")
                    except Exception as exc:  # noqa: BLE001
                        self.last_error = f"init: {type(exc).__name__}: {str(exc)[:160]}"
                        next_init_retry = time.monotonic() + 10.0
                if res is None:
                    self._record_gap("vector_db_unavailable")
                    continue
            try:
                self._process_item(item, **res)
            except VectorStoreUnavailable as exc:
                logger.warning("shared_semantic_frame_deferred: %s", exc)
                self._record_gap(f"vector_db_unavailable: {str(exc)[:120]}")
            except Exception:
                logger.exception("shared_semantic_frame_failed")

    def _process_item(
        self,
        item: dict[str, Any],
        *,
        provider: Any,
        store: Any,
        scene_coll: str,
        obj_coll: str,
        thumb_root: Any,
        obj_thumb_root: Any,
        model_id: str,
        model_revision: str,
    ) -> None:
        ts = float(item["timestamp_sec"])
        image = item["image_bgr"]
        if image is None:
            return
        # Temporal subsample for embeddings (rules already got every stride frame).
        if (ts - self._last_scene_ts) < self.sample_interval_sec * 0.85:
            # Still may index objects on track refresh — only skip scene
            do_scene = False
        else:
            do_scene = True
            if self.index_policy == "efficient" and self._prev_gray is not None:
                change = scene_change_score(self._prev_gray, image)
                do_scene = change >= 0.04 or (ts - self._last_scene_ts) >= self.sample_interval_sec * 2
        self._prev_gray = downscale_gray(image)

        timestamp_ms = int(ts * 1000)
        frame_index = int(item["frame_index"])
        width, height = int(item["width"]), int(item["height"])
        frame_thumb_name = f"{timestamp_ms:09d}.jpg"
        frame_thumb_rel = f"{self.asset_id}/{frame_thumb_name}"
        wrote_thumb = False

        def ensure_thumb() -> None:
            nonlocal wrote_thumb
            if not wrote_thumb:
                write_thumbnail(image, thumb_root / frame_thumb_name)
                wrote_thumb = True

        if do_scene:
            ensure_thumb()
            vecs = provider.embed_images([image])
            store.upsert_frames(
                collection=scene_coll,
                vectors=vecs,
                payloads=[
                    {
                        "kind": "scene",
                        "asset_id": self.asset_id,
                        "camera_id": self.camera_id,
                        "frame_index": frame_index,
                        "timestamp_ms": timestamp_ms,
                        "width": width,
                        "height": height,
                        "thumbnail_rel": frame_thumb_rel,
                        "model_id": model_id,
                        "model_revision": model_revision,
                        "index_config_version": SEMANTIC_INDEX_CONFIG_VERSION,
                        "sample_interval_sec": self.sample_interval_sec,
                        "index_policy": self.index_policy,
                        "shared_session_id": self.session_id,
                    }
                ],
            )
            self.stored_scenes += 1
            self._last_scene_ts = ts
            if self.counters is not None:
                self.counters.scene_embeddings += 1

        # Objects — reuse detections from shared YOLOX (no second inference).
        obj_imgs = []
        obj_meta = []
        for di, det in enumerate(item.get("detections") or []):
            bbox = det.get("bbox") or []
            if len(bbox) != 4:
                continue
            crop = extract_object_crop(image, bbox)
            if crop is None:
                continue
            cls = str(det.get("class") or det.get("class_name") or "")
            conf = float(det.get("confidence") or 0.0)
            tid = det.get("track_id")
            track_id = int(tid) if tid is not None else None
            area = crop.crop_width * crop.crop_height
            keep, _ = self._gate.should_index(
                track_id=track_id,
                class_name=cls,
                confidence=conf,
                crop_area=area,
                timestamp_ms=timestamp_ms,
                policy=self.index_policy,
            )
            if not keep:
                continue
            ensure_thumb()
            if area < 48 * 48:
                thumb_rel = frame_thumb_rel
            else:
                name = f"{timestamp_ms:09d}_{di:02d}_t{track_id if track_id is not None else 'x'}_{cls}.jpg"
                write_thumbnail(crop.image_bgr, obj_thumb_root / name)
                thumb_rel = f"{self.asset_id}/{name}"
            hsv = compact_hsv_scores(analyze_crop_color_hsv(crop.image_bgr))
            obj_imgs.append(crop.image_bgr)
            obj_meta.append(
                {
                    "kind": "object",
                    "asset_id": self.asset_id,
                    "camera_id": self.camera_id,
                    "frame_index": frame_index,
                    "timestamp_ms": timestamp_ms,
                    "class_name": cls,
                    "confidence": conf,
                    "bbox_xyxy": list(crop.bbox_xyxy),
                    "frame_width": width,
                    "frame_height": height,
                    "crop_width": crop.crop_width,
                    "crop_height": crop.crop_height,
                    "thumbnail_rel": thumb_rel,
                    "frame_thumbnail_rel": frame_thumb_rel,
                    "model_id": model_id,
                    "model_revision": model_revision,
                    "index_config_version": SEMANTIC_OBJECT_INDEX_VERSION,
                    "sample_interval_sec": self.sample_interval_sec,
                    "track_id": track_id,
                    "track_scope": self.session_id,
                    "index_policy": self.index_policy,
                    "color_hsv": hsv,
                    "color_hsv_version": COLOR_HSV_PAYLOAD_VERSION,
                    "shared_session_id": self.session_id,
                }
            )
        if obj_imgs:
            vecs = provider.embed_images(obj_imgs)
            store.upsert_objects(collection=obj_coll, vectors=vecs, payloads=obj_meta)
            self.stored_objects += len(obj_meta)
            if self.counters is not None:
                self.counters.object_embeddings += len(obj_meta)
