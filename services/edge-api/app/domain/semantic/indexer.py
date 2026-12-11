"""Background semantic indexing jobs — scene, object, or hybrid."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from app.domain.semantic import (
    COLOR_HSV_PAYLOAD_VERSION,
    DEFAULT_CROP_PAD_RATIO,
    DEFAULT_INDEX_MODE,
    DEFAULT_INDEX_POLICY,
    DEFAULT_SAMPLE_INTERVAL_SEC,
    SEMANTIC_INDEX_CONFIG_VERSION,
    SEMANTIC_MODEL_ID,
    SEMANTIC_MODEL_REVISION,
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
from app.domain.semantic.sampler import (
    estimate_sample_count,
    iter_sampled_frames,
    normalize_sample_interval,
    write_thumbnail,
)
from app.domain.semantic.vector_store import VectorStoreUnavailable, get_vector_store

logger = logging.getLogger(__name__)


@dataclass
class IndexJobState:
    id: str
    asset_id: str
    camera_id: str | None
    status: str = "pending"  # pending|indexing|completed|failed|cancelled
    sample_interval_sec: float = DEFAULT_SAMPLE_INTERVAL_SEC
    execution_provider: str = "auto"
    effective_provider: str | None = None
    detector_provider: str | None = None
    index_mode: str = DEFAULT_INDEX_MODE  # scene|object|hybrid
    index_policy: str = DEFAULT_INDEX_POLICY  # baseline|efficient
    error_he: str | None = None
    total_frames_est: int = 0
    processed_frames: int = 0
    stored_embeddings: int = 0
    detected_objects: int = 0
    stored_objects: int = 0
    skipped_objects: int = 0
    skipped_scenes: int = 0
    coverage_gaps: int = 0
    object_counts: dict[str, int] = field(default_factory=dict)
    started_at: float | None = None
    finished_at: float | None = None
    elapsed_sec: float = 0.0
    embeddings_per_sec: float = 0.0
    model_id: str = SEMANTIC_MODEL_ID
    model_revision: str = SEMANTIC_MODEL_REVISION
    index_config_version: str = SEMANTIC_INDEX_CONFIG_VERSION
    object_index_version: str = SEMANTIC_OBJECT_INDEX_VERSION
    cancel_requested: bool = False
    mock: bool = False
    crop_pad_ratio: float = DEFAULT_CROP_PAD_RATIO

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "asset_id": self.asset_id,
            "camera_id": self.camera_id,
            "status": self.status,
            "sample_interval_sec": self.sample_interval_sec,
            "execution_provider": self.execution_provider,
            "effective_provider": self.effective_provider,
            "detector_provider": self.detector_provider,
            "index_mode": self.index_mode,
            "index_policy": self.index_policy,
            "error_he": self.error_he,
            "total_frames_est": self.total_frames_est,
            "processed_frames": self.processed_frames,
            "stored_embeddings": self.stored_embeddings,
            "detected_objects": self.detected_objects,
            "stored_objects": self.stored_objects,
            "skipped_objects": self.skipped_objects,
            "skipped_scenes": self.skipped_scenes,
            "coverage_gaps": self.coverage_gaps,
            "object_counts": dict(self.object_counts),
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "elapsed_sec": round(self.elapsed_sec, 2),
            "embeddings_per_sec": round(self.embeddings_per_sec, 2),
            "model_id": self.model_id,
            "model_revision": self.model_revision,
            "index_config_version": self.index_config_version,
            "object_index_version": self.object_index_version,
            "progress_pct": round(
                (100.0 * self.processed_frames / self.total_frames_est)
                if self.total_frames_est > 0
                else 0.0,
                1,
            ),
        }


_jobs: dict[str, IndexJobState] = {}
_asset_job: dict[str, str] = {}
_lock = threading.Lock()
_index_mutex = threading.Lock()


def get_job(job_id: str) -> IndexJobState | None:
    with _lock:
        return _jobs.get(job_id)


def get_active_job_for_asset(asset_id: str) -> IndexJobState | None:
    with _lock:
        jid = _asset_job.get(asset_id)
        if not jid:
            return None
        job = _jobs.get(jid)
        if job and job.status in {"pending", "indexing"}:
            return job
        return None


def list_jobs(limit: int = 50) -> list[IndexJobState]:
    with _lock:
        jobs = sorted(_jobs.values(), key=lambda j: j.started_at or 0.0, reverse=True)
        return jobs[:limit]


def cancel_job(job_id: str) -> IndexJobState | None:
    with _lock:
        job = _jobs.get(job_id)
        if not job:
            return None
        if job.status in {"pending", "indexing"}:
            job.cancel_requested = True
            if job.status == "pending":
                job.status = "cancelled"
                job.finished_at = time.time()
        return job


def start_index_job(
    *,
    asset_id: str,
    camera_id: str | None,
    video_path: str,
    duration_sec: float,
    fps: float,
    sample_interval_sec: float | None = None,
    execution_provider: str = "auto",
    index_mode: str = DEFAULT_INDEX_MODE,
    index_policy: str = DEFAULT_INDEX_POLICY,
    mock: bool = False,
    crop_pad_ratio: float = DEFAULT_CROP_PAD_RATIO,
    on_complete: Callable[[IndexJobState], None] | None = None,
) -> IndexJobState:
    interval = normalize_sample_interval(sample_interval_sec)
    mode = (index_mode or DEFAULT_INDEX_MODE).strip().lower()
    if mode not in {"scene", "object", "hybrid"}:
        mode = DEFAULT_INDEX_MODE
    policy = (index_policy or DEFAULT_INDEX_POLICY).strip().lower()
    if policy not in {"baseline", "efficient"}:
        policy = DEFAULT_INDEX_POLICY
    existing = get_active_job_for_asset(asset_id)
    if existing:
        return existing
    # Defer optional background indexing when resources are constrained.
    ok, reason = indexing_allowed()
    if not ok and not mock:
        job = IndexJobState(
            id=f"semjob_{uuid.uuid4().hex[:12]}",
            asset_id=asset_id,
            camera_id=camera_id,
            sample_interval_sec=interval,
            execution_provider=execution_provider,
            index_mode=mode,
            index_policy=policy,
            mock=mock,
            crop_pad_ratio=crop_pad_ratio,
            started_at=time.time(),
            finished_at=time.time(),
            status="failed",
            error_he=f"אינדוקס נדחה זמנית — משאבים לא מספיקים. {reason or ''}".strip(),
        )
        with _lock:
            _jobs[job.id] = job
        return job
    job = IndexJobState(
        id=f"semjob_{uuid.uuid4().hex[:12]}",
        asset_id=asset_id,
        camera_id=camera_id,
        sample_interval_sec=interval,
        execution_provider=execution_provider,
        index_mode=mode,
        index_policy=policy,
        total_frames_est=estimate_sample_count(
            duration_sec=duration_sec, fps=fps, interval_sec=interval
        ),
        mock=mock,
        crop_pad_ratio=crop_pad_ratio,
        started_at=time.time(),
        status="pending",
    )
    with _lock:
        _jobs[job.id] = job
        _asset_job[asset_id] = job.id

    def _run() -> None:
        try:
            _execute_job(job, video_path=video_path)
        finally:
            if on_complete is not None:
                try:
                    on_complete(job)
                except Exception:
                    logger.exception("semantic_on_complete_failed job=%s", job.id)

    threading.Thread(target=_run, name=f"semantic-index-{job.id}", daemon=True).start()
    return job


def _execute_job(job: IndexJobState, *, video_path: str) -> None:
    job.status = "indexing"
    t0 = time.time()
    store = get_vector_store()
    thumb_root = thumbnails_dir(job.asset_id)
    obj_thumb_root = object_thumbnails_dir(job.asset_id)
    do_scene = job.index_mode in {"scene", "hybrid"}
    do_object = job.index_mode in {"object", "hybrid"}
    scene_batch_imgs: list = []
    scene_batch_meta: list[dict[str, Any]] = []
    obj_batch_imgs: list = []
    obj_batch_meta: list[dict[str, Any]] = []
    batch_size = 2 if not job.mock else 8
    counts: Counter[str] = Counter()

    try:
        with _index_mutex:
            provider = get_embedding_provider(
                execution_provider=job.execution_provider, mock=job.mock
            )
            info = provider.device_info()
            job.effective_provider = str(info.get("effective_device") or job.execution_provider)
            job.model_id = str(info.get("model_id") or SEMANTIC_MODEL_ID)
            job.model_revision = str(info.get("model_revision") or SEMANTIC_MODEL_REVISION)

            if do_scene:
                store.delete_asset_vectors(
                    asset_id=job.asset_id,
                    model_id=job.model_id,
                    index_config_version=job.index_config_version,
                )
                if thumb_root.exists():
                    for p in thumb_root.glob("*.jpg"):
                        try:
                            p.unlink()
                        except OSError:
                            pass
                scene_coll = store.ensure_collection(
                    dim=provider.dim,
                    model_id=job.model_id,
                    index_config_version=job.index_config_version,
                )
            else:
                scene_coll = ""

            if do_object:
                store.delete_asset_object_vectors(
                    asset_id=job.asset_id,
                    model_id=job.model_id,
                    index_config_version=job.object_index_version,
                )
                if obj_thumb_root.exists():
                    for p in obj_thumb_root.glob("*.jpg"):
                        try:
                            p.unlink()
                        except OSError:
                            pass
                obj_coll = store.ensure_object_collection(
                    dim=provider.dim,
                    model_id=job.model_id,
                    index_config_version=job.object_index_version,
                )
            else:
                obj_coll = ""

            def flush_scene() -> None:
                nonlocal scene_batch_imgs, scene_batch_meta
                if not scene_batch_imgs:
                    return
                vecs = provider.embed_images(scene_batch_imgs)
                store.upsert_frames(
                    collection=scene_coll, vectors=vecs, payloads=scene_batch_meta
                )
                job.stored_embeddings += len(scene_batch_meta)
                scene_batch_imgs = []
                scene_batch_meta = []

            def flush_objects() -> None:
                nonlocal obj_batch_imgs, obj_batch_meta
                if not obj_batch_imgs:
                    return
                vecs = provider.embed_images(obj_batch_imgs)
                store.upsert_objects(
                    collection=obj_coll, vectors=vecs, payloads=obj_batch_meta
                )
                job.stored_objects += len(obj_batch_meta)
                obj_batch_imgs = []
                obj_batch_meta = []

            detect_fn = None
            track_scope = f"{job.asset_id}:{job.id}"
            track_fps = max(1.0, 1.0 / max(job.sample_interval_sec, 0.1))
            object_gate = EfficientObjectGate()
            prev_scene_gray = None
            last_scene_ts_ms: int | None = None
            max_scene_gap_ms = int(max(job.sample_interval_sec, 2.0) * 1000.0 * 2)

            if do_object and not job.mock:
                from app.domain.semantic.detector_bridge import (
                    detect_and_track,
                    detector_info,
                    reset_tracker,
                )

                detect_fn = detect_and_track
                reset_tracker(track_scope)
                try:
                    import numpy as _np

                    detect_fn(
                        _np.zeros((64, 64, 3), dtype=_np.uint8),
                        scope_id=track_scope,
                        frame_rate=track_fps,
                        execution_provider=job.execution_provider,
                    )
                    dinfo = detector_info()
                    job.detector_provider = str(
                        dinfo.get("gpu_device_name")
                        or dinfo.get("active_providers")
                        or dinfo.get("status")
                    )
                except Exception as exc:
                    logger.warning("semantic_detector_warmup_failed: %s", exc)

            for sample in iter_sampled_frames(
                video_path, interval_sec=job.sample_interval_sec
            ):
                if job.cancel_requested:
                    if do_scene:
                        flush_scene()
                    if do_object:
                        flush_objects()
                    job.status = "cancelled"
                    job.finished_at = time.time()
                    job.elapsed_sec = job.finished_at - (job.started_at or t0)
                    job.object_counts = dict(counts)
                    return

                # Mid-job resource check — pause optional work, do not crash rules path.
                ok, reason = indexing_allowed()
                if not ok and not job.mock:
                    job.coverage_gaps += 1
                    logger.warning(
                        "semantic_index_paused_resources asset=%s reason=%s",
                        job.asset_id,
                        reason,
                    )
                    if do_scene:
                        flush_scene()
                    if do_object:
                        flush_objects()
                    job.status = "failed"
                    job.error_he = (
                        f"אינדוקס הופסק באמצע בגלל מחסור במשאבים. {reason or ''}"
                    ).strip()
                    job.finished_at = time.time()
                    job.elapsed_sec = job.finished_at - (job.started_at or t0)
                    job.object_counts = dict(counts)
                    return

                frame_thumb_name = f"{sample.timestamp_ms:09d}.jpg"
                frame_thumb_rel = f"{job.asset_id}/{frame_thumb_name}"
                wrote_frame_thumb = False

                def ensure_frame_thumb() -> None:
                    nonlocal wrote_frame_thumb
                    if wrote_frame_thumb:
                        return
                    write_thumbnail(sample.image_bgr, thumb_root / frame_thumb_name)
                    wrote_frame_thumb = True

                if do_scene:
                    keep_scene = True
                    if job.index_policy == "efficient" and prev_scene_gray is not None:
                        change = scene_change_score(prev_scene_gray, sample.image_bgr)
                        gap_ok = (
                            last_scene_ts_ms is None
                            or (sample.timestamp_ms - last_scene_ts_ms) >= max_scene_gap_ms
                        )
                        # Keep on visible change OR max refresh interval.
                        keep_scene = change >= 0.04 or gap_ok
                    if keep_scene:
                        ensure_frame_thumb()
                        scene_batch_imgs.append(sample.image_bgr)
                        scene_batch_meta.append(
                            {
                                "kind": "scene",
                                "asset_id": job.asset_id,
                                "camera_id": job.camera_id,
                                "frame_index": sample.frame_index,
                                "timestamp_ms": sample.timestamp_ms,
                                "width": sample.width,
                                "height": sample.height,
                                "thumbnail_rel": frame_thumb_rel,
                                "model_id": job.model_id,
                                "model_revision": job.model_revision,
                                "index_config_version": job.index_config_version,
                                "sample_interval_sec": job.sample_interval_sec,
                                "index_policy": job.index_policy,
                            }
                        )
                        last_scene_ts_ms = sample.timestamp_ms
                        if len(scene_batch_imgs) >= batch_size:
                            flush_scene()
                    else:
                        job.skipped_scenes += 1
                    prev_scene_gray = downscale_gray(sample.image_bgr)

                if do_object:
                    if job.mock:
                        h, w = sample.image_bgr.shape[:2]
                        dets = [
                            {
                                "class_name": "car",
                                "confidence": 0.9,
                                "bbox": [w * 0.3, h * 0.3, w * 0.7, h * 0.7],
                                "track_id": 1,
                            }
                        ]
                    else:
                        assert detect_fn is not None
                        dets = detect_fn(
                            sample.image_bgr,
                            scope_id=track_scope,
                            frame_rate=track_fps,
                            execution_provider=job.execution_provider,
                        )
                    job.detected_objects += len(dets)
                    for di, det in enumerate(dets):
                        crop = extract_object_crop(
                            sample.image_bgr,
                            det["bbox"],
                            pad_ratio=job.crop_pad_ratio,
                        )
                        if crop is None:
                            continue
                        cls = str(det.get("class_name") or "")
                        conf = float(det.get("confidence") or 0.0)
                        area = int(crop.crop_width) * int(crop.crop_height)
                        tid = det.get("track_id")
                        track_id = int(tid) if tid is not None else None
                        keep, _reason = object_gate.should_index(
                            track_id=track_id,
                            class_name=cls,
                            confidence=conf,
                            crop_area=area,
                            timestamp_ms=sample.timestamp_ms,
                            policy=job.index_policy,
                        )
                        if not keep:
                            job.skipped_objects += 1
                            continue
                        counts[cls] += 1
                        ensure_frame_thumb()
                        # Object preview: reuse frame thumb when crop is tiny; else crop thumb.
                        if area < 48 * 48:
                            obj_thumb_rel = frame_thumb_rel
                        else:
                            obj_name = (
                                f"{sample.timestamp_ms:09d}_{di:02d}"
                                f"_t{track_id if track_id is not None else 'x'}_{cls}.jpg"
                            )
                            write_thumbnail(crop.image_bgr, obj_thumb_root / obj_name)
                            obj_thumb_rel = f"{job.asset_id}/{obj_name}"
                        hsv = compact_hsv_scores(analyze_crop_color_hsv(crop.image_bgr))
                        obj_batch_imgs.append(crop.image_bgr)
                        obj_batch_meta.append(
                            {
                                "kind": "object",
                                "asset_id": job.asset_id,
                                "camera_id": job.camera_id,
                                "frame_index": sample.frame_index,
                                "timestamp_ms": sample.timestamp_ms,
                                "class_name": cls,
                                "confidence": conf,
                                "bbox_xyxy": list(crop.bbox_xyxy),
                                "frame_width": sample.width,
                                "frame_height": sample.height,
                                "crop_width": crop.crop_width,
                                "crop_height": crop.crop_height,
                                "thumbnail_rel": obj_thumb_rel,
                                "frame_thumbnail_rel": frame_thumb_rel,
                                "model_id": job.model_id,
                                "model_revision": job.model_revision,
                                "index_config_version": job.object_index_version,
                                "sample_interval_sec": job.sample_interval_sec,
                                "pad_ratio": job.crop_pad_ratio,
                                "track_id": track_id,
                                "track_scope": track_scope,
                                "index_policy": job.index_policy,
                                "color_hsv": hsv,
                                "color_hsv_version": COLOR_HSV_PAYLOAD_VERSION,
                            }
                        )
                        if len(obj_batch_imgs) >= batch_size:
                            flush_objects()

                job.processed_frames += 1
                job.elapsed_sec = time.time() - (job.started_at or t0)
                if job.elapsed_sec > 0:
                    done = job.stored_embeddings + job.stored_objects
                    job.embeddings_per_sec = done / job.elapsed_sec

            if do_scene:
                flush_scene()
            if do_object:
                flush_objects()
            if do_object and not job.mock:
                from app.domain.semantic.detector_bridge import reset_tracker

                reset_tracker(track_scope)
            if job.processed_frames > 0:
                job.total_frames_est = job.processed_frames
            job.object_counts = dict(counts)
            job.status = "completed"
            job.finished_at = time.time()
            job.elapsed_sec = job.finished_at - (job.started_at or t0)
            if job.elapsed_sec > 0:
                job.embeddings_per_sec = (
                    job.stored_embeddings + job.stored_objects
                ) / job.elapsed_sec
            logger.info(
                "semantic_index_completed asset=%s mode=%s policy=%s frames=%s objects=%s skipped_obj=%s sec=%.1f",
                job.asset_id,
                job.index_mode,
                job.index_policy,
                job.stored_embeddings,
                job.stored_objects,
                job.skipped_objects,
                job.elapsed_sec,
            )
    except Exception as exc:
        logger.exception("semantic_index_failed asset=%s", job.asset_id)
        job.status = "failed"
        job.error_he = _error_he(exc)
        job.finished_at = time.time()
        job.elapsed_sec = job.finished_at - (job.started_at or t0)
        job.object_counts = dict(counts)


def _error_he(exc: Exception) -> str:
    msg = str(exc)
    low = msg.lower()
    if isinstance(exc, VectorStoreUnavailable):
        return (
            "מסד הווקטורים (Qdrant Server) אינו זמין - האינדוקס נעצר. "
            "הפעילו את Qdrant והריצו אינדוקס מחדש (reindex)."
        )
    if "cuda" in low and "available" in low:
        return "CUDA לא זמין. בחרו auto/cpu או התקינו runtime מתאים."
    if "out of memory" in low or "oom" in low:
        return "זיכרון GPU/RAM לא מספיק. נסו interval גדול יותר או cpu."
    if "optional deps" in low or "transformers" in low or "torch" in low:
        return "חסרות תלויות סמנטיות (torch/transformers)."
    if "Cannot open video" in msg:
        return "לא ניתן לפתוח את קובץ הווידאו לאינדוקס."
    return f"אינדוקס נכשל: {msg[:180]}"


def delete_asset_index(asset_id: str) -> dict[str, Any]:
    store = get_vector_store()
    removed_scene = store.delete_asset_vectors(asset_id=asset_id)
    removed_obj = store.delete_asset_object_vectors(asset_id=asset_id)
    thumb_deleted = 0
    for root in (thumbnails_dir(asset_id), object_thumbnails_dir(asset_id)):
        if root.exists():
            for p in root.glob("*.jpg"):
                try:
                    p.unlink()
                    thumb_deleted += 1
                except OSError:
                    pass
            try:
                root.rmdir()
            except OSError:
                pass
    return {
        "asset_id": asset_id,
        "vectors_removed": removed_scene + removed_obj,
        "scene_vectors_removed": removed_scene,
        "object_vectors_removed": removed_obj,
        "thumbnails_removed": thumb_deleted,
    }


def resolve_index_status(
    live_status: str, *, frames: int, objects: int, last_outcome: str | None
) -> tuple[str, str | None]:
    """Presentation status for an asset: (status, partial_reason).

    ``last_outcome`` is the terminal state of the most recent job (failed|cancelled|completed|None).
    A job that failed or was cancelled never yields "completed": vectors it already wrote are kept
    (never deleted) but shown as ``partial``; with no vectors it is plain ``failed``/``cancelled``.
    An active job (indexing/pending) always wins.
    """
    if live_status in ("indexing", "pending"):
        return live_status, None
    has_data = frames > 0 or objects > 0
    if last_outcome in ("failed", "cancelled"):
        if has_data:
            return "partial", last_outcome
        return last_outcome, None
    if live_status == "not_indexed" and has_data:
        return "completed", None
    return live_status, None


def index_status_for_asset(asset_id: str) -> dict[str, Any]:
    store = get_vector_store()
    scene_count = store.count_frames(asset_id=asset_id)
    obj_count = store.count_objects(asset_id=asset_id)
    active = get_active_job_for_asset(asset_id)
    latest = None
    with _lock:
        for j in _jobs.values():
            if j.asset_id != asset_id:
                continue
            if latest is None or (j.started_at or 0) > (latest.started_at or 0):
                latest = j
    if active:
        status = active.status
    elif scene_count > 0 or obj_count > 0:
        status = "completed"
        if scene_count > 0 and obj_count == 0:
            status = "stale"  # scene-only Phase 2 index — needs hybrid upgrade
    elif latest and latest.status == "failed":
        status = "failed"
    else:
        status = "not_indexed"
    return {
        "asset_id": asset_id,
        "status": status,
        "indexed_frames": scene_count,
        "indexed_objects": obj_count,
        "has_scene_index": scene_count > 0,
        "has_object_index": obj_count > 0,
        "needs_object_upgrade": scene_count > 0 and obj_count == 0,
        "job": active.to_dict() if active else (latest.to_dict() if latest else None),
    }
