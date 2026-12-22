"""Semantic Video Search API — development feature."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_db
from app.adapters.models import SemanticIndexState, VideoLabAsset
from app.core.config import get_settings
from app.core.timestamps import to_utc_z
from app.core.deps import CurrentUser, get_current_user
from app.core.errors import AppError, NotFoundError
from app.domain.semantic import (
    ALLOWED_INDEX_MODES,
    ALLOWED_INDEX_POLICIES,
    ALLOWED_RESULT_LIMITS,
    ALLOWED_SAMPLE_INTERVALS_SEC,
    ALLOWED_SEARCH_MODES,
    DEFAULT_DEDUP_WINDOW_SEC,
    DEFAULT_INDEX_MODE,
    DEFAULT_INDEX_POLICY,
    DEFAULT_RESULT_LIMIT,
    DEFAULT_SAMPLE_INTERVAL_SEC,
    DEFAULT_SEARCH_MODE,
    SEMANTIC_INDEX_CONFIG_VERSION,
    SEMANTIC_MODEL_ID,
    SEMANTIC_OBJECT_INDEX_VERSION,
)
from app.domain.semantic import indexer as semantic_indexer
from app.domain.semantic.embeddings import get_embedding_provider, reset_embedding_provider
from app.domain.semantic.paths import semantic_root
from app.domain.semantic.query_parser import SUPPORTED_OBJECT_CLASSES, parse_query
from app.domain.semantic.resource_guards import guard_status
from app.domain.semantic.search_service import SemanticSearchService, normalize_limit
from app.domain.semantic.storage_diagnostics import build_storage_report, retention_dry_run
from app.domain.semantic.vector_diagnostics import vector_db_status
from app.domain.semantic.vector_store import VectorStoreUnavailable, get_vector_store
from app.domain.video_lab import service as video_lab

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/semantic", tags=["semantic"])


def _require_semantic() -> None:
    settings = get_settings()
    if not settings.is_feature_enabled("semantic_search"):
        raise AppError("חיפוש סמנטי כבוי", code="feature_disabled", status_code=403)
    if settings.environment.lower() not in {"development", "dev", "local", "test"}:
        raise AppError("חיפוש סמנטי זמין רק במצב פיתוח", code="dev_only", status_code=403)


def _use_mock() -> bool:
    settings = get_settings()
    return bool(getattr(settings, "semantic_use_mock", False)) or settings.environment.lower() == "test"


class IndexRequest(BaseModel):
    asset_ids: list[str] = Field(min_length=1)
    sample_interval_sec: float = DEFAULT_SAMPLE_INTERVAL_SEC
    execution_provider: str = "auto"
    index_mode: str = DEFAULT_INDEX_MODE
    index_policy: str = DEFAULT_INDEX_POLICY


class ReindexRequest(BaseModel):
    sample_interval_sec: float = DEFAULT_SAMPLE_INTERVAL_SEC
    execution_provider: str = "auto"
    index_mode: str = DEFAULT_INDEX_MODE
    index_policy: str = DEFAULT_INDEX_POLICY


class SearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    asset_ids: list[str] | None = None
    limit: int = DEFAULT_RESULT_LIMIT
    dedup_window_sec: float = DEFAULT_DEDUP_WINDOW_SEC
    search_mode: str = DEFAULT_SEARCH_MODE
    class_filter: list[str] | None = None
    color_filter: str | None = None
    include_weak: bool = False


async def _persist_state(db: AsyncSession, job: semantic_indexer.IndexJobState) -> None:
    import json

    row = await db.get(SemanticIndexState, job.asset_id)
    if row is None:
        row = SemanticIndexState(asset_id=job.asset_id)
        db.add(row)
    row.status = job.status if job.status != "pending" else "indexing"
    row.sample_interval_sec = job.sample_interval_sec
    row.execution_provider = job.execution_provider
    row.effective_provider = job.effective_provider
    row.model_id = job.model_id
    row.model_revision = job.model_revision
    row.index_config_version = job.index_config_version
    row.indexed_frames = job.stored_embeddings
    row.last_job_id = job.id
    row.error_he = job.error_he
    if hasattr(row, "indexed_objects"):
        row.indexed_objects = job.stored_objects
    if hasattr(row, "index_mode"):
        row.index_mode = job.index_mode
    if hasattr(row, "object_counts_json"):
        row.object_counts_json = json.dumps(job.object_counts, ensure_ascii=False)
    if hasattr(row, "has_scene_index"):
        row.has_scene_index = job.stored_embeddings > 0 or job.index_mode in {"scene", "hybrid"}
    if hasattr(row, "has_object_index"):
        row.has_object_index = job.stored_objects > 0
    if job.status == "completed":
        from datetime import UTC, datetime

        row.indexed_at = datetime.now(tz=UTC)
        row.status = "completed"
    elif job.status in {"failed", "cancelled"}:
        row.status = job.status
    await db.commit()


_VECTOR_DB_DOWN_HE = (
    "מסד הווקטורים (Qdrant Server) אינו זמין. הפעילו אותו "
    "(docker compose -f infra/docker/docker-compose.qdrant.yml up -d, או dev_edge_start.ps1) ונסו שוב."
)


def _vector_db_unavailable(exc: Exception) -> AppError:
    """Actionable 503 for semantic endpoints when the vector database cannot be reached."""
    return AppError(
        _VECTOR_DB_DOWN_HE,
        code="vector_db_unavailable",
        status_code=503,
        details={"reason": str(exc)[:300]},
    )


def _status_counts_sync(asset_ids: list[str], hinted: set[str]) -> dict[str, Any]:
    """Blocking vector counts for /status (runs in a worker thread)."""
    out: dict[str, Any] = {
        "frames": 0,
        "objects": 0,
        "indexed_videos": len(hinted & set(asset_ids)),
        "error": None,
    }
    try:
        store = get_vector_store()
        out["frames"] = store.count_frames()
        out["objects"] = store.count_objects()
        for aid in asset_ids:
            if aid in hinted:
                continue
            if store.count_frames(asset_id=aid) > 0 or store.count_objects(asset_id=aid) > 0:
                out["indexed_videos"] += 1
    except Exception as exc:  # noqa: BLE001
        out["error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
    return out


@router.get("/status")
async def semantic_status(
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    _require_semantic()
    mock = _use_mock()
    provider_info: dict[str, Any]
    try:
        # Lazy: do not force full model load on status unless already loaded
        from app.domain.semantic import embeddings as emb

        if emb._provider_singleton is not None:  # noqa: SLF001
            provider_info = emb._provider_singleton.device_info()  # noqa: SLF001
        else:
            provider_info = {
                "model_id": SEMANTIC_MODEL_ID,
                "status": "not_loaded",
                "mock_default": mock,
                "license": "apache-2.0",
            }
    except Exception as exc:
        provider_info = {"status": "error", "error": str(exc)}

    assets = await video_lab.list_assets(db)
    states = (
        await db.execute(select(SemanticIndexState))
    ).scalars().all()
    by_asset = {s.asset_id: s for s in states}

    hinted = {
        a.id
        for a in assets
        if by_asset.get(a.id)
        and (
            by_asset[a.id].indexed_frames > 0
            or getattr(by_asset[a.id], "indexed_objects", 0) > 0
        )
    }
    # Qdrant calls are blocking network I/O - keep them off the event loop.
    vdb = await asyncio.to_thread(vector_db_status)
    if vdb.get("connected"):
        counts = await asyncio.to_thread(_status_counts_sync, [a.id for a in assets], hinted)
    else:
        # Vector DB down: report counts as unavailable (null), never as a fabricated 0, and do not
        # spend retry budgets on calls that cannot succeed.
        counts = {
            "frames": None,
            "objects": None,
            "indexed_videos": None,
            "error": vdb.get("last_error") or "vector_db_unavailable",
        }
    store_error = counts["error"] or (None if vdb.get("connected") else vdb.get("last_error"))
    indexed_videos = counts["indexed_videos"]
    storage_report = await asyncio.to_thread(build_storage_report)
    vdb_storage = vdb.get("storage") or {}
    if vdb.get("mode") == "server":
        vector_bytes = vdb_storage.get("total_bytes") if vdb_storage.get("available") else None
        collection_bytes = vdb_storage.get("per_collection_bytes") or {}
    else:
        try:
            local_store = get_vector_store()
            vector_bytes = await asyncio.to_thread(local_store.storage_size_bytes)
            collection_bytes = await asyncio.to_thread(local_store.collection_storage_bytes)
        except Exception:  # noqa: BLE001 - embedded store locked/unavailable
            vector_bytes, collection_bytes = None, {}
    reclaim_note = (
        "ב-Qdrant Server מחיקת נקודות אינה משחררת דיסק מיידית (דחיסה ברקע); "
        "מחיקת collection שלמה משחררת מקום."
        if vdb.get("mode") == "server"
        else "מחיקת נקודות ב-Qdrant Local אינה מצמצמת מיד את קבצי SQLite; "
        "לשחרור דיסק יש לבצע rebuild/compaction מבודד או מעבר ל-Qdrant Server."
    )
    return {
        "feature_enabled": True,
        "model": provider_info,
        "index_config_version": SEMANTIC_INDEX_CONFIG_VERSION,
        "object_index_version": SEMANTIC_OBJECT_INDEX_VERSION,
        "allowed_sample_intervals_sec": list(ALLOWED_SAMPLE_INTERVALS_SEC),
        "allowed_result_limits": list(ALLOWED_RESULT_LIMITS),
        "allowed_index_modes": list(ALLOWED_INDEX_MODES),
        "allowed_index_policies": list(ALLOWED_INDEX_POLICIES),
        "default_index_policy": DEFAULT_INDEX_POLICY,
        "allowed_search_modes": list(ALLOWED_SEARCH_MODES),
        "supported_object_classes": sorted(SUPPORTED_OBJECT_CLASSES),
        # Local: bytes on disk. Server: logical data bytes from Server telemetry, or null if unavailable.
        "vector_storage_bytes": vector_bytes,
        "vector_storage_source": (vdb_storage.get("source") if vdb_storage else None)
        or ("local_directory_scan" if vdb.get("mode") == "local" else None),
        "collection_storage_bytes": collection_bytes,
        "storage": storage_report,
        "vector_db": vdb,
        "resource_guards": guard_status(),
        "indexed_frame_count": counts["frames"],
        "indexed_object_count": counts["objects"],
        "indexed_video_count": indexed_videos,
        "asset_count": len(assets),
        "semantic_data_dir": str(semantic_root()),
        "vector_store_error": store_error,
        "qdrant_reclaim_note_he": reclaim_note,
    }


@router.get("/indexes")
async def list_indexes(
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    _require_semantic()
    assets = await video_lab.list_assets(db)
    states = {
        s.asset_id: s
        for s in (await db.execute(select(SemanticIndexState))).scalars().all()
    }
    def _gather_live(asset_ids: list[str]) -> dict[str, dict[str, Any]]:
        # Blocking Qdrant round-trips: run in a worker thread, never on the event loop.
        store = get_vector_store()
        res: dict[str, dict[str, Any]] = {}
        for aid in asset_ids:
            live_ = semantic_indexer.index_status_for_asset(aid)
            frames_ = int(live_.get("indexed_frames") or store.count_frames(asset_id=aid))
            objects_ = int(live_.get("indexed_objects") or store.count_objects(asset_id=aid))
            res[aid] = {"live": live_, "frames": frames_, "objects": objects_}
        return res

    try:
        gathered = await asyncio.to_thread(_gather_live, [a.id for a in assets])
    except VectorStoreUnavailable as exc:
        raise _vector_db_unavailable(exc) from exc
    out: list[dict[str, Any]] = []
    for a in assets:
        g = gathered[a.id]
        live = g["live"]
        row = states.get(a.id)
        frames = g["frames"]
        objects = g["objects"]
        # Terminal outcome of the most recent job: in-memory job first (immediate), else the persisted
        # row (survives restarts; startup marks interrupted jobs as failed).
        job_d = live.get("job") or None
        last_outcome = (job_d or {}).get("status") if job_d else None
        if last_outcome not in ("failed", "cancelled", "completed"):
            last_outcome = row.status if row is not None and row.status in ("failed", "cancelled") else None
        status, partial_reason = semantic_indexer.resolve_index_status(
            live["status"], frames=frames, objects=objects, last_outcome=last_outcome
        )
        out.append(
            {
                **video_lab.asset_to_dict(a),
                "index_status": status,
                "partial_reason": partial_reason,
                "last_job_error_he": (job_d or {}).get("error_he") if job_d else (row.error_he if row else None),
                "indexed_frames": frames,
                "indexed_objects": objects,
                "has_scene_index": bool(live.get("has_scene_index")),
                "has_object_index": bool(live.get("has_object_index")),
                "needs_object_upgrade": bool(live.get("needs_object_upgrade")),
                "object_counts": (live.get("job") or {}).get("object_counts")
                if live.get("job")
                else None,
                "index_mode": (live.get("job") or {}).get("index_mode")
                if live.get("job")
                else getattr(row, "index_mode", None) if row else None,
                "indexed_at": to_utc_z(row.indexed_at) if row and row.indexed_at else None,
                "model_id": row.model_id if row else None,
                "sample_interval_sec": row.sample_interval_sec if row else None,
                "job": live.get("job"),
            }
        )
    return out


@router.post("/index")
async def start_indexing(
    body: IndexRequest,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    _require_semantic()
    if body.sample_interval_sec not in ALLOWED_SAMPLE_INTERVALS_SEC:
        raise AppError("מרווח דגימה לא חוקי", code="invalid_interval", status_code=400)
    ep = body.execution_provider.strip().lower()
    if ep not in {"auto", "cuda", "cpu"}:
        raise AppError("ספק הרצה לא חוקי", code="invalid_provider", status_code=400)
    mode = (body.index_mode or DEFAULT_INDEX_MODE).strip().lower()
    if mode not in ALLOWED_INDEX_MODES:
        raise AppError("מצב אינדוקס לא חוקי", code="invalid_index_mode", status_code=400)
    policy = (body.index_policy or DEFAULT_INDEX_POLICY).strip().lower()
    if policy not in ALLOWED_INDEX_POLICIES:
        raise AppError("מדיניות אינדוקס לא חוקית", code="invalid_index_policy", status_code=400)

    # Refuse up front (actionable 503) instead of accepting a job that is certain to fail.
    # No fallback to another database: the job is simply not started.
    try:
        probe = await asyncio.to_thread(lambda: get_vector_store().ping())
    except Exception as exc:  # noqa: BLE001 - configuration / locked embedded store
        raise _vector_db_unavailable(exc) from exc
    if not probe["ok"]:
        raise _vector_db_unavailable(RuntimeError(probe.get("error") or "unreachable"))

    jobs = []
    for asset_id in body.asset_ids:
        asset = await video_lab.get_asset(db, asset_id)
        if asset is None:
            raise NotFoundError("asset")
        path = Path(asset.stored_path)
        if not path.is_file():
            raise AppError("קובץ וידאו חסר בדיסק", code="missing_video", status_code=404)

        def on_complete(job: semantic_indexer.IndexJobState) -> None:
            import asyncio

            from app.adapters.db import get_session_factory

            async def _persist() -> None:
                factory = get_session_factory()
                async with factory() as session:
                    await _persist_state(session, job)

            try:
                loop = asyncio.new_event_loop()
                loop.run_until_complete(_persist())
                loop.close()
            except Exception:
                logger.exception("semantic_persist_failed job=%s", job.id)

        job = semantic_indexer.start_index_job(
            asset_id=asset.id,
            camera_id=asset.camera_id,
            video_path=str(path),
            duration_sec=float(asset.duration_sec or 0),
            fps=float(asset.fps or 0),
            sample_interval_sec=body.sample_interval_sec,
            execution_provider=ep,
            index_mode=mode,
            index_policy=policy,
            mock=_use_mock(),
            on_complete=on_complete,
        )
        # Mark indexing in DB immediately
        row = await db.get(SemanticIndexState, asset.id)
        if row is None:
            row = SemanticIndexState(asset_id=asset.id)
            db.add(row)
        row.status = "indexing"
        row.sample_interval_sec = job.sample_interval_sec
        row.execution_provider = ep
        row.last_job_id = job.id
        row.error_he = None
        if hasattr(row, "index_mode"):
            row.index_mode = mode
        await db.commit()
        jobs.append(job.to_dict())
    return {"jobs": jobs}


@router.get("/jobs/{job_id}")
async def get_job(
    job_id: str,
    _user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_semantic()
    job = semantic_indexer.get_job(job_id)
    if job is None:
        raise NotFoundError("job")
    return job.to_dict()


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(
    job_id: str,
    _user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_semantic()
    job = semantic_indexer.cancel_job(job_id)
    if job is None:
        raise NotFoundError("job")
    return job.to_dict()


@router.delete("/indexes/{asset_id}")
async def delete_index(
    asset_id: str,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    _require_semantic()
    asset = await video_lab.get_asset(db, asset_id)
    if asset is None:
        raise NotFoundError("asset")
    try:
        result = await asyncio.to_thread(semantic_indexer.delete_asset_index, asset_id)
    except VectorStoreUnavailable as exc:
        raise _vector_db_unavailable(exc) from exc
    row = await db.get(SemanticIndexState, asset_id)
    if row is not None:
        row.status = "not_indexed"
        row.indexed_frames = 0
        row.indexed_at = None
        row.error_he = None
        await db.commit()
    return result


@router.post("/indexes/{asset_id}/reindex")
async def reindex(
    asset_id: str,
    body: ReindexRequest | None = None,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    _require_semantic()
    opts = body or ReindexRequest()
    req = IndexRequest(
        asset_ids=[asset_id],
        sample_interval_sec=opts.sample_interval_sec,
        execution_provider=opts.execution_provider,
        index_mode=opts.index_mode,
        index_policy=opts.index_policy,
    )
    return await start_indexing(req, _user, db)


@router.get("/storage/retention-dry-run")
async def retention_preview(
    older_than_days: int | None = Query(default=None, ge=1, le=3650),
    _user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Report-only retention preview — does not delete data."""
    _require_semantic()
    return await asyncio.to_thread(retention_dry_run, older_than_days=older_than_days)


@router.post("/search")
async def search(
    body: SearchRequest,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    _require_semantic()
    limit = normalize_limit(body.limit)
    mode = (body.search_mode or DEFAULT_SEARCH_MODE).strip().lower()
    if mode not in ALLOWED_SEARCH_MODES:
        raise AppError("מצב חיפוש לא חוקי", code="invalid_search_mode", status_code=400)
    if body.asset_ids:
        for aid in body.asset_ids:
            if await video_lab.get_asset(db, aid) is None:
                raise NotFoundError("asset")
    service = SemanticSearchService(
        execution_provider="auto",
        mock=_use_mock(),
    )
    try:
        # Embedding + Qdrant I/O are blocking: run in a worker thread so the API stays responsive.
        outcome = await asyncio.to_thread(
            lambda: service.search(
                query=body.query,
                asset_ids=body.asset_ids,
                limit=limit,
                dedup_window_sec=body.dedup_window_sec,
                search_mode=mode,
                class_filter=body.class_filter,
                color_filter=body.color_filter,
                include_weak=body.include_weak,
            )
        )
    except ValueError as exc:
        code = str(exc)
        raise AppError("שאילתה לא חוקית", code=code, status_code=400) from exc
    except VectorStoreUnavailable as exc:
        logger.warning("semantic_search_vector_db_unavailable: %s", exc)
        raise _vector_db_unavailable(exc) from exc
    except Exception as exc:
        logger.exception("semantic_search_failed")
        raise AppError(f"חיפוש נכשל: {exc}", code="search_failed", status_code=500) from exc

    assets = {a.id: a for a in await video_lab.list_assets(db)}

    def _hit_dict(h) -> dict[str, Any]:
        asset = assets.get(h.asset_id)
        thumb = h.thumbnail_rel
        crop = h.crop_thumbnail_rel
        return {
            "rank": h.rank,
            "asset_id": h.asset_id,
            "camera_id": h.camera_id,
            "video_name": asset.name_he if asset else h.asset_id,
            "frame_index": h.frame_index,
            "timestamp_ms": h.timestamp_ms,
            "timestamp_sec": h.timestamp_sec,
            "width": h.width,
            "height": h.height,
            "thumbnail_url": f"/api/v1/semantic/thumbnails/{thumb}" if thumb else None,
            "crop_thumbnail_url": (
                f"/api/v1/semantic/object-thumbnails/{crop}" if crop else None
            ),
            "score": h.score,
            "point_id": h.point_id,
            "result_kind": h.result_kind,
            "class_name": h.class_name,
            "confidence": h.confidence,
            "bbox_xyxy": list(h.bbox_xyxy) if h.bbox_xyxy else None,
            "color_decision": h.color_decision,
            "decision": h.decision,
            "rejection_reason": h.rejection_reason,
        }

    return {
        "query": body.query.strip(),
        "limit": limit,
        "search_mode": outcome.mode,
        "parsed_query": outcome.parsed,
        "latency_ms": outcome.latency_ms,
        "provider": outcome.provider or service.diagnostics(),
        "empty_message_he": outcome.empty_message_he,
        "rejected_count": outcome.rejected_count,
        "results": [_hit_dict(h) for h in outcome.results],
        "weak_results": [_hit_dict(h) for h in outcome.weak_results],
    }


@router.post("/parse-query")
async def parse_query_endpoint(
    body: SearchRequest,
    _user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_semantic()
    parsed = parse_query(body.query, forced_mode=body.search_mode)
    return parsed.to_dict()


@router.get("/thumbnails/{asset_id}/{filename}")
async def get_thumbnail(
    asset_id: str,
    filename: str,
    _user: CurrentUser = Depends(get_current_user),
) -> FileResponse:
    _require_semantic()
    if ".." in asset_id or ".." in filename or "/" in filename or "\\" in filename:
        raise AppError("נתיב לא חוקי", code="invalid_path", status_code=400)
    if not filename.endswith(".jpg"):
        raise AppError("סוג קובץ לא נתמך", code="invalid_file", status_code=400)
    path = semantic_root() / "thumbnails" / asset_id / filename
    if not path.is_file():
        # fallback object thumbs misrouted
        alt = semantic_root() / "object-thumbnails" / asset_id / filename
        if alt.is_file():
            return FileResponse(alt, media_type="image/jpeg")
        raise NotFoundError("thumbnail")
    return FileResponse(path, media_type="image/jpeg")


@router.get("/object-thumbnails/{asset_id}/{filename}")
async def get_object_thumbnail(
    asset_id: str,
    filename: str,
    _user: CurrentUser = Depends(get_current_user),
) -> FileResponse:
    _require_semantic()
    if ".." in asset_id or ".." in filename or "/" in filename or "\\" in filename:
        raise AppError("נתיב לא חוקי", code="invalid_path", status_code=400)
    if not filename.endswith(".jpg"):
        raise AppError("סוג קובץ לא נתמך", code="invalid_file", status_code=400)
    path = semantic_root() / "object-thumbnails" / asset_id / filename
    if not path.is_file():
        raise NotFoundError("thumbnail")
    return FileResponse(path, media_type="image/jpeg")


@router.post("/warmup")
async def warmup(
    execution_provider: str = Query(default="auto"),
    _user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    """Eager-load the embedding model (dev diagnostics)."""
    _require_semantic()
    ep = execution_provider.strip().lower()
    if ep not in {"auto", "cuda", "cpu"}:
        raise AppError("ספק הרצה לא חוקי", code="invalid_provider", status_code=400)
    try:
        reset_embedding_provider()
        provider = get_embedding_provider(execution_provider=ep, mock=_use_mock())
        return {"ok": True, **provider.device_info()}
    except Exception as exc:
        raise AppError(str(exc), code="model_init_failed", status_code=500) from exc
