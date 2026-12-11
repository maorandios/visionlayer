"""Hybrid scene/object semantic retrieval with attribute matching and rejection."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Sequence

import numpy as np

from app.domain.semantic import (
    ALLOWED_RESULT_LIMITS,
    DEFAULT_DEDUP_WINDOW_SEC,
    DEFAULT_RESULT_LIMIT,
    DEFAULT_SEARCH_MODE,
    OBJECT_ACCEPT_MIN_SCORE,
    SCENE_ACCEPT_MIN_SCORE,
    SEMANTIC_INDEX_CONFIG_VERSION,
    SEMANTIC_MODEL_ID,
    SEMANTIC_OBJECT_INDEX_VERSION,
)
from app.domain.semantic.color_attr import decide_color
from app.domain.semantic.embeddings import EmbeddingProvider, get_embedding_provider
from app.domain.semantic.paths import object_thumbnails_dir, semantic_root
from app.domain.semantic.query_parser import ParsedQuery, parse_query
from app.domain.semantic.vector_store import (
    FrameVectorRecord,
    ObjectVectorRecord,
    SemanticVectorStore,
    collection_name,
    get_vector_store,
    object_collection_name,
)


@dataclass(frozen=True, slots=True)
class SemanticSearchHit:
    rank: int
    asset_id: str
    camera_id: str | None
    frame_index: int
    timestamp_ms: int
    timestamp_sec: float
    width: int
    height: int
    thumbnail_rel: str
    score: float | None
    point_id: str
    result_kind: str = "scene"  # scene|object
    class_name: str | None = None
    confidence: float | None = None
    bbox_xyxy: tuple[float, float, float, float] | None = None
    crop_thumbnail_rel: str | None = None
    frame_thumbnail_rel: str | None = None
    color_decision: dict[str, Any] | None = None
    decision: str = "accepted"  # accepted|weak|rejected
    rejection_reason: str | None = None


@dataclass
class SearchOutcome:
    query: str
    mode: str
    parsed: dict[str, Any]
    results: list[SemanticSearchHit] = field(default_factory=list)
    weak_results: list[SemanticSearchHit] = field(default_factory=list)
    rejected_count: int = 0
    latency_ms: float = 0.0
    empty_message_he: str | None = None
    provider: dict[str, Any] = field(default_factory=dict)


def normalize_limit(limit: int | None) -> int:
    value = int(limit) if limit is not None else DEFAULT_RESULT_LIMIT
    if value in ALLOWED_RESULT_LIMITS:
        return value
    return min(ALLOWED_RESULT_LIMITS, key=lambda x: abs(x - value))


def dedupe_adjacent(
    hits: Sequence[FrameVectorRecord],
    *,
    window_sec: float = DEFAULT_DEDUP_WINDOW_SEC,
) -> list[FrameVectorRecord]:
    window_ms = int(max(0.0, window_sec) * 1000.0)
    if window_ms <= 0:
        return list(hits)
    kept: list[FrameVectorRecord] = []
    for hit in hits:
        conflict = False
        for k in kept:
            if k.asset_id != hit.asset_id:
                continue
            if abs(k.timestamp_ms - hit.timestamp_ms) <= window_ms:
                conflict = True
                break
        if not conflict:
            kept.append(hit)
    return kept


def _bbox_iou(
    a: tuple[float, float, float, float],
    b: tuple[float, float, float, float],
) -> float:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    aa = max(0.0, ax2 - ax1) * max(0.0, ay2 - ay1)
    bb = max(0.0, bx2 - bx1) * max(0.0, by2 - by1)
    return float(inter / (aa + bb - inter + 1e-9))


def dedupe_adjacent_objects(
    hits: Sequence[ObjectVectorRecord],
    *,
    window_sec: float = DEFAULT_DEDUP_WINDOW_SEC,
    iou_threshold: float = 0.5,
) -> list[ObjectVectorRecord]:
    """Collapse near-duplicate observations of the *same* object.

    Distinct same-class objects in the same/nearby frames are kept when:
    - track_id differs (when present), or
    - bbox IoU is below ``iou_threshold``.
    Legacy class+time-only collapse is intentionally not used.
    """
    from app.domain.semantic import DEFAULT_OBJECT_DEDUP_IOU

    iou_thr = float(iou_threshold if iou_threshold is not None else DEFAULT_OBJECT_DEDUP_IOU)
    window_ms = int(max(0.0, window_sec) * 1000.0)
    if window_ms <= 0:
        return list(hits)
    kept: list[ObjectVectorRecord] = []
    for hit in hits:
        conflict = False
        for k in kept:
            if k.asset_id != hit.asset_id:
                continue
            if k.class_name != hit.class_name:
                continue
            if abs(k.timestamp_ms - hit.timestamp_ms) > window_ms:
                continue
            # Same video-local track → duplicate observation
            if (
                hit.track_id is not None
                and k.track_id is not None
                and hit.track_id == k.track_id
            ):
                conflict = True
                break
            # Same frame index with high overlap → same physical object
            if hit.frame_index == k.frame_index and _bbox_iou(hit.bbox_xyxy, k.bbox_xyxy) >= iou_thr:
                conflict = True
                break
            # Adjacent time, high IoU, and no conflicting distinct track ids
            if _bbox_iou(hit.bbox_xyxy, k.bbox_xyxy) >= iou_thr:
                if hit.track_id is None or k.track_id is None or hit.track_id == k.track_id:
                    conflict = True
                    break
        if not conflict:
            kept.append(hit)
    return kept


class SemanticSearchService:
    def __init__(
        self,
        *,
        provider: EmbeddingProvider | None = None,
        store: SemanticVectorStore | None = None,
        mock: bool = False,
        execution_provider: str = "auto",
    ) -> None:
        self._mock = mock
        self._execution_provider = execution_provider
        self._provider = provider
        self._store = store or get_vector_store()
        self.last_latency_ms: float | None = None

    def _get_provider(self) -> EmbeddingProvider:
        if self._provider is not None:
            return self._provider
        return get_embedding_provider(
            execution_provider=self._execution_provider, mock=self._mock
        )

    def search(
        self,
        *,
        query: str,
        asset_ids: Sequence[str] | None = None,
        limit: int | None = None,
        dedup_window_sec: float = DEFAULT_DEDUP_WINDOW_SEC,
        fetch_multiplier: int = 4,
        search_mode: str = DEFAULT_SEARCH_MODE,
        class_filter: Sequence[str] | None = None,
        color_filter: str | None = None,
        include_weak: bool = False,
    ) -> SearchOutcome:
        text = (query or "").strip()
        if len(text) < 2:
            raise ValueError("query_too_short")
        if len(text) > 500:
            raise ValueError("query_too_long")

        forced = (search_mode or "auto").strip().lower()
        if forced not in {"auto", "object", "scene"}:
            forced = "auto"
        parsed = parse_query(text, forced_mode=forced)
        if class_filter:
            parsed.object_classes = [c for c in class_filter if c]
            parsed.object_query_confident = bool(parsed.object_classes)
            if forced == "auto":
                parsed.mode = "object"
        if color_filter:
            parsed.color = color_filter.strip().lower()

        mode = parsed.mode
        # Auto: object only when confident class; else scene
        if forced == "auto":
            mode = "object" if parsed.object_query_confident else "scene"
        elif forced == "object":
            mode = "object"
        else:
            mode = "scene"

        top_k = normalize_limit(limit)
        provider = self._get_provider()
        t0 = time.perf_counter()
        if mode == "object":
            outcome = self._search_objects(
                provider=provider,
                parsed=parsed,
                asset_ids=asset_ids,
                top_k=top_k,
                dedup_window_sec=dedup_window_sec,
                fetch_multiplier=fetch_multiplier,
                include_weak=include_weak,
            )
        else:
            outcome = self._search_scenes(
                provider=provider,
                parsed=parsed,
                asset_ids=asset_ids,
                top_k=top_k,
                dedup_window_sec=dedup_window_sec,
                fetch_multiplier=fetch_multiplier,
                include_weak=include_weak,
            )
        outcome.latency_ms = (time.perf_counter() - t0) * 1000.0
        self.last_latency_ms = outcome.latency_ms
        outcome.provider = provider.device_info()
        if not outcome.results:
            outcome.empty_message_he = "לא נמצאו תוצאות מתאימות לחיפוש."
        return outcome

    def _search_scenes(
        self,
        *,
        provider: EmbeddingProvider,
        parsed: ParsedQuery,
        asset_ids: Sequence[str] | None,
        top_k: int,
        dedup_window_sec: float,
        fetch_multiplier: int,
        include_weak: bool,
    ) -> SearchOutcome:
        qvec = provider.embed_texts([parsed.original])[0]
        coll = collection_name(
            model_id=provider.model_id,
            index_config_version=SEMANTIC_INDEX_CONFIG_VERSION,
        )
        try:
            self._store.ensure_collection(
                dim=provider.dim,
                model_id=provider.model_id,
                index_config_version=SEMANTIC_INDEX_CONFIG_VERSION,
            )
        except Exception:
            pass
        raw = self._store.search(
            collection=coll,
            query_vector=qvec,
            limit=max(top_k * max(1, fetch_multiplier), top_k),
            asset_ids=list(asset_ids) if asset_ids else None,
        )
        deduped = dedupe_adjacent(raw, window_sec=dedup_window_sec)
        accepted: list[SemanticSearchHit] = []
        weak: list[SemanticSearchHit] = []
        rejected = 0
        for h in deduped:
            score = float(h.score or 0.0)
            if score >= SCENE_ACCEPT_MIN_SCORE:
                decision = "accepted"
                reason = None
            elif score >= SCENE_ACCEPT_MIN_SCORE * 0.7:
                decision = "weak"
                reason = "below_scene_threshold"
            else:
                decision = "rejected"
                reason = "low_scene_similarity"
                rejected += 1
                continue
            hit = SemanticSearchHit(
                rank=0,
                asset_id=h.asset_id,
                camera_id=h.camera_id,
                frame_index=h.frame_index,
                timestamp_ms=h.timestamp_ms,
                timestamp_sec=h.timestamp_ms / 1000.0,
                width=h.width,
                height=h.height,
                thumbnail_rel=h.thumbnail_rel,
                score=h.score,
                point_id=h.point_id,
                result_kind="scene",
                decision=decision,
                rejection_reason=reason,
            )
            if decision == "accepted":
                accepted.append(hit)
            else:
                weak.append(hit)
        ranked = [
            SemanticSearchHit(
                rank=i,
                asset_id=h.asset_id,
                camera_id=h.camera_id,
                frame_index=h.frame_index,
                timestamp_ms=h.timestamp_ms,
                timestamp_sec=h.timestamp_sec,
                width=h.width,
                height=h.height,
                thumbnail_rel=h.thumbnail_rel,
                score=h.score,
                point_id=h.point_id,
                result_kind="scene",
                decision=h.decision,
                rejection_reason=h.rejection_reason,
            )
            for i, h in enumerate(accepted[:top_k], start=1)
        ]
        return SearchOutcome(
            query=parsed.original,
            mode="scene",
            parsed=parsed.to_dict(),
            results=ranked,
            weak_results=weak[:top_k] if include_weak else [],
            rejected_count=rejected,
        )

    def _search_objects(
        self,
        *,
        provider: EmbeddingProvider,
        parsed: ParsedQuery,
        asset_ids: Sequence[str] | None,
        top_k: int,
        dedup_window_sec: float,
        fetch_multiplier: int,
        include_weak: bool,
    ) -> SearchOutcome:
        classes = list(parsed.object_classes)
        if not classes:
            # Explicit object mode without class — do not silently fall back to scene
            return SearchOutcome(
                query=parsed.original,
                mode="object",
                parsed=parsed.to_dict(),
                results=[],
                weak_results=[],
                rejected_count=0,
                empty_message_he=(
                    "לא זוהתה מחלקת אובייקט נתמכת בשאילתה. "
                    "בחרו מחלקה ידנית או עברו למצב סצנה."
                ),
            )

        qvec = provider.embed_texts([parsed.original])[0]
        coll = object_collection_name(
            model_id=provider.model_id,
            index_config_version=SEMANTIC_OBJECT_INDEX_VERSION,
        )
        try:
            self._store.ensure_object_collection(
                dim=provider.dim,
                model_id=provider.model_id,
                index_config_version=SEMANTIC_OBJECT_INDEX_VERSION,
            )
        except Exception:
            pass

        # Hard class filter — trees/people never eligible for car queries.
        # Over-fetch when color filtering may reject candidates.
        base_limit = max(top_k * max(1, fetch_multiplier), top_k * 3)
        fetch_limit = base_limit * (3 if parsed.color else 1)
        need_vectors = bool(parsed.color) and not self._mock
        raw = self._store.search_objects(
            collection=coll,
            query_vector=qvec,
            limit=fetch_limit,
            asset_ids=list(asset_ids) if asset_ids else None,
            class_names=classes,
            with_vectors=need_vectors,
        )
        if not raw:
            return SearchOutcome(
                query=parsed.original,
                mode="object",
                parsed=parsed.to_dict(),
                results=[],
                rejected_count=0,
                empty_message_he="לא נמצאו תוצאות מתאימות לחיפוש.",
            )

        # Attribute validation BEFORE temporal dedupe so distinct same-class
        # objects are scored; then dedupe near-duplicates of the same object.
        accepted: list[SemanticSearchHit] = []
        weak: list[SemanticSearchHit] = []
        rejected = 0
        pre_dedupe_hits: list[tuple[ObjectVectorRecord, dict[str, Any] | None]] = []

        for h in raw:
            score = float(h.score or 0.0)
            if score < OBJECT_ACCEPT_MIN_SCORE:
                rejected += 1
                continue
            color_dec = None
            if parsed.color and not self._mock:
                payload = h.payload or {}
                hsv_scores = payload.get("color_hsv")
                if not isinstance(hsv_scores, dict):
                    hsv_scores = None
                emb = h.vector
                crop = None
                # Indexed embedding preferred; crop load only if HSV missing.
                if hsv_scores is None:
                    crop = self._load_crop_bgr(h)
                if emb is None and crop is not None:
                    # Legacy index without retrieved vectors — last resort.
                    try:
                        emb = provider.embed_images([crop])[0]
                    except Exception:
                        emb = None
                color_dec = decide_color(
                    requested=parsed.color,
                    object_class=h.class_name,
                    crop_bgr=crop,
                    crop_embedding=emb,
                    provider=provider,
                    hsv_scores=hsv_scores,
                )
                if not color_dec.accepted:
                    rejected += 1
                    if include_weak:
                        weak.append(
                            self._object_hit(
                                h,
                                rank=0,
                                decision="rejected",
                                reason=color_dec.reason,
                                color_dec=color_dec.to_dict(),
                            )
                        )
                    continue
            pre_dedupe_hits.append((h, color_dec.to_dict() if color_dec else None))

        # Dedupe on surviving candidates (IoU / track aware).
        surviving = [h for h, _ in pre_dedupe_hits]
        color_by_id = {h.point_id: cd for h, cd in pre_dedupe_hits}
        deduped = dedupe_adjacent_objects(surviving, window_sec=dedup_window_sec)
        for h in deduped:
            accepted.append(
                self._object_hit(
                    h,
                    rank=0,
                    decision="accepted",
                    reason=None,
                    color_dec=color_by_id.get(h.point_id),
                )
            )

        # Rank: semantic score + color combined boost
        def sort_key(hit: SemanticSearchHit) -> float:
            base = float(hit.score or 0.0)
            boost = 0.0
            if hit.color_decision:
                boost = 0.15 * float(hit.color_decision.get("combined_score") or 0.0)
            conf = 0.05 * float(hit.confidence or 0.0)
            return base + boost + conf

        accepted.sort(key=sort_key, reverse=True)
        ranked: list[SemanticSearchHit] = []
        for i, h in enumerate(accepted[:top_k], start=1):
            ranked.append(
                SemanticSearchHit(
                    rank=i,
                    asset_id=h.asset_id,
                    camera_id=h.camera_id,
                    frame_index=h.frame_index,
                    timestamp_ms=h.timestamp_ms,
                    timestamp_sec=h.timestamp_sec,
                    width=h.width,
                    height=h.height,
                    thumbnail_rel=h.thumbnail_rel,
                    score=h.score,
                    point_id=h.point_id,
                    result_kind=h.result_kind,
                    class_name=h.class_name,
                    confidence=h.confidence,
                    bbox_xyxy=h.bbox_xyxy,
                    crop_thumbnail_rel=h.crop_thumbnail_rel,
                    frame_thumbnail_rel=h.frame_thumbnail_rel,
                    color_decision=h.color_decision,
                    decision=h.decision,
                    rejection_reason=h.rejection_reason,
                )
            )
        return SearchOutcome(
            query=parsed.original,
            mode="object",
            parsed=parsed.to_dict(),
            results=ranked,
            weak_results=weak[:top_k] if include_weak else [],
            rejected_count=rejected,
        )

    def _object_hit(
        self,
        h: ObjectVectorRecord,
        *,
        rank: int,
        decision: str,
        reason: str | None,
        color_dec: dict[str, Any] | None,
    ) -> SemanticSearchHit:
        return SemanticSearchHit(
            rank=rank,
            asset_id=h.asset_id,
            camera_id=h.camera_id,
            frame_index=h.frame_index,
            timestamp_ms=h.timestamp_ms,
            timestamp_sec=h.timestamp_ms / 1000.0,
            width=h.frame_width,
            height=h.frame_height,
            thumbnail_rel=h.frame_thumbnail_rel or h.thumbnail_rel,
            score=h.score,
            point_id=h.point_id,
            result_kind="object",
            class_name=h.class_name,
            confidence=h.confidence,
            bbox_xyxy=h.bbox_xyxy,
            crop_thumbnail_rel=h.thumbnail_rel,
            frame_thumbnail_rel=h.frame_thumbnail_rel,
            color_decision=color_dec,
            decision=decision,
            rejection_reason=reason,
        )

    def _load_crop_bgr(self, h: ObjectVectorRecord) -> np.ndarray | None:
        import cv2

        rel = h.thumbnail_rel
        if not rel:
            return None
        # thumbnail_rel is "{asset_id}/{filename}" under object-thumbnails
        path = semantic_root() / "object-thumbnails" / rel
        if not path.is_file():
            path = object_thumbnails_dir(h.asset_id) / Path(rel).name
        if not path.is_file():
            return None
        img = cv2.imread(str(path))
        return img

    def diagnostics(self) -> dict[str, Any]:
        provider = self._get_provider()
        info = provider.device_info()
        info["last_search_latency_ms"] = self.last_latency_ms
        info["indexed_frames"] = self._store.count_frames(model_id=provider.model_id)
        info["indexed_objects"] = self._store.count_objects(model_id=provider.model_id)
        info["vector_storage_bytes"] = self._store.storage_size_bytes()
        info["model_id_expected"] = SEMANTIC_MODEL_ID
        return info
