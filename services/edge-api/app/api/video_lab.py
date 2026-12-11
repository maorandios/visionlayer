"""Video Test Lab API — development only."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.db import get_db, get_session_factory
from app.adapters.models import Event
from app.api.event_broadcast import broadcast_event_created
from app.api.event_serializers import event_to_payload
from app.bus.event_bus import bus
from app.core.config import get_settings
from app.core.deps import CurrentUser, get_current_user
from app.core.errors import AppError, NotFoundError
from app.domain.pipeline.detection_pipeline import TOPIC_DETECTIONS
from app.domain.video_lab import service as video_lab

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/video-lab", tags=["video-lab"])


def _require_video_lab() -> None:
    settings = get_settings()
    if not settings.is_feature_enabled("video_lab"):
        raise AppError("מעבדת וידאו כבויה", code="feature_disabled", status_code=403)
    if settings.environment.lower() not in {"development", "dev", "local", "test"}:
        raise AppError("מעבדת וידאו זמינה רק במצב פיתוח", code="dev_only", status_code=403)


@router.get("/assets")
async def list_assets(
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    _require_video_lab()
    assets = await video_lab.list_assets(db)
    return [video_lab.asset_to_dict(a) for a in assets]


@router.post("/assets")
async def upload_asset(
    name_he: str = Form(...),
    location: str | None = Form(None),
    file: UploadFile = File(...),
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    _require_video_lab()
    content = await file.read()
    asset = await video_lab.create_asset_from_upload(
        db,
        filename=file.filename or "video.mp4",
        content=content,
        name_he=name_he.strip() or "סרטון בדיקה",
        location=(location or "").strip() or None,
    )
    return video_lab.asset_to_dict(asset)


@router.get("/assets/{asset_id}")
async def get_asset(
    asset_id: str,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    _require_video_lab()
    asset = await video_lab.get_asset(db, asset_id)
    return video_lab.asset_to_dict(asset)


@router.delete("/assets/{asset_id}")
async def delete_asset(
    asset_id: str,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    _require_video_lab()
    await video_lab.delete_asset(db, asset_id)
    return {"status": "deleted"}


@router.get("/assets/{asset_id}/video")
async def stream_video(
    asset_id: str,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    _require_video_lab()
    asset = await video_lab.get_asset(db, asset_id)
    path = Path(asset.stored_path)
    if not path.is_file():
        raise NotFoundError("קובץ הווידאו לא נמצא")
    return FileResponse(path, media_type="video/mp4", filename=asset.original_filename)


@router.get("/assets/{asset_id}/preview")
async def preview_frame(
    asset_id: str,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    _require_video_lab()
    asset = await video_lab.get_asset(db, asset_id)
    if not asset.preview_frame_path or not Path(asset.preview_frame_path).is_file():
        raise NotFoundError("תצוגה מקדימה לא נמצאה")
    return FileResponse(asset.preview_frame_path, media_type="image/jpeg")


# Progressive rule evaluation + WebSocket: events stream during evaluation,
# not only after the entire batch (and not blocked on Event Media generation).
_RULE_CHUNK_SIZE = 250


async def _run_pipeline_chunked(
    *,
    pipeline: Any,
    detections: list[dict[str, Any]],
    analysis_run_id: str,
    session: AsyncSession,
    clear_trackers,
) -> list[str]:
    """Evaluate detections in chronological chunks; broadcast after each chunk.

    Detection inference still completes before rules (existing architecture), but
    alerts are delivered incrementally during rule evaluation — not held until
    gallery / Event Media finish.
    """
    if not detections:
        return []
    clear_trackers(str(detections[0].get("camera_id")))
    ordered = sorted(
        detections,
        key=lambda d: (float(d.get("timestamp") or 0.0), int(d.get("track_id") or 0)),
    )
    all_ids: list[str] = []
    n = len(ordered)
    for start in range(0, n, _RULE_CHUNK_SIZE):
        chunk = ordered[start : start + _RULE_CHUNK_SIZE]
        is_last = start + _RULE_CHUNK_SIZE >= n
        ids = await pipeline.handle_batch(
            chunk,
            once_per_track=True,
            metrics_scope="video_lab",
            analysis_run_id=analysis_run_id,
            finalize=is_last,
            allow_stale_expiry=is_last,
            # End-of-video flush is metrics-only — not a physical zone exit (Phase 1.6).
            emit_exit_rules=False,
        )
        for event_id in ids:
            row = await session.get(Event, event_id)
            if row is not None:
                await broadcast_event_created(event_to_payload(row))
        all_ids.extend(ids)
    return all_ids


async def _publish_factory(request: Request, db: AsyncSession):
    async def publish_and_collect(detections: list[dict[str, Any]], analysis_run_id: str) -> list[str]:
        pipeline = getattr(request.app.state, "detection_pipeline", None)
        if pipeline is None:
            ids: list[str] = []
            for detection in detections:
                request.app.state.last_batch_event_ids = []
                await bus.publish(TOPIC_DETECTIONS, detection)
                ids.extend(list(getattr(request.app.state, "last_batch_event_ids", []) or []))
            for event_id in ids:
                row = await db.get(Event, event_id)
                if row is not None:
                    await broadcast_event_created(event_to_payload(row))
            return ids

        def clear_trackers(cam: str) -> None:
            tracker = getattr(request.app.state, "zone_tracker", None)
            line_tracker = getattr(request.app.state, "line_tracker", None)
            if tracker is not None:
                tracker.clear_camera(cam)
            if line_tracker is not None:
                line_tracker.clear_camera(cam)

        return await _run_pipeline_chunked(
            pipeline=pipeline,
            detections=detections,
            analysis_run_id=analysis_run_id,
            session=db,
            clear_trackers=clear_trackers,
        )

    return publish_and_collect


def _clear_tracker_factory(request: Request):
    def clear_tracker(camera_id: str) -> None:
        tracker = getattr(request.app.state, "zone_tracker", None)
        if tracker is not None:
            tracker.clear_camera(camera_id)
        line_tracker = getattr(request.app.state, "line_tracker", None)
        if line_tracker is not None:
            line_tracker.clear_camera(camera_id)
        counters = getattr(request.app.state, "counters", None)
        if counters is not None:
            counters.clear()
        pipeline = getattr(request.app.state, "detection_pipeline", None)
        if pipeline is not None and hasattr(pipeline, "clear_run_dedupe"):
            pipeline.clear_run_dedupe()

    return clear_tracker


async def start_analysis_for_asset(
    *,
    request: Request,
    db: AsyncSession,
    asset_id: str,
    wait: bool = False,
    debug_mode: bool = False,
    test_start_datetime: str | None = None,
    expected_results: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Shared orchestration used by Video Lab analyze and Camera AI Test."""
    settings = get_settings()
    block = wait or settings.environment.lower() in {"test"}

    publish_and_collect = await _publish_factory(request, db)
    clear_tracker = _clear_tracker_factory(request)

    if block:
        job = await video_lab.run_analysis(
            db,
            asset_id=asset_id,
            publish_and_collect=publish_and_collect,
            clear_tracker=clear_tracker,
            prefer_onnx=True,
            debug_mode=debug_mode,
            test_start_datetime=test_start_datetime,
            expected_results=expected_results,
        )
        return video_lab.job_to_dict(job)

    job = await video_lab.create_running_job(db, asset_id=asset_id)
    job_id = job.id
    app = request.app

    async def _background() -> None:
        session_factory = get_session_factory()
        try:
            async with session_factory() as session:

                async def publish(detections: list[dict[str, Any]], analysis_run_id: str) -> list[str]:
                    pipeline = getattr(app.state, "detection_pipeline", None)
                    if pipeline is None:
                        ids: list[str] = []
                        for detection in detections:
                            app.state.last_batch_event_ids = []
                            await bus.publish(TOPIC_DETECTIONS, detection)
                            ids.extend(list(getattr(app.state, "last_batch_event_ids", []) or []))
                        for event_id in ids:
                            row = await session.get(Event, event_id)
                            if row is not None:
                                await broadcast_event_created(event_to_payload(row))
                        return ids

                    def clear_trackers(cam: str) -> None:
                        tracker = getattr(app.state, "zone_tracker", None)
                        if tracker is not None:
                            tracker.clear_camera(cam)
                        line_tracker = getattr(app.state, "line_tracker", None)
                        if line_tracker is not None:
                            line_tracker.clear_camera(cam)

                    return await _run_pipeline_chunked(
                        pipeline=pipeline,
                        detections=detections,
                        analysis_run_id=analysis_run_id,
                        session=session,
                        clear_trackers=clear_trackers,
                    )

                def clear(camera_id: str) -> None:
                    tracker = getattr(app.state, "zone_tracker", None)
                    if tracker is not None:
                        tracker.clear_camera(camera_id)
                    line_tracker = getattr(app.state, "line_tracker", None)
                    if line_tracker is not None:
                        line_tracker.clear_camera(camera_id)
                    counters = getattr(app.state, "counters", None)
                    if counters is not None:
                        counters.clear()

                running = await video_lab.get_job(session, job_id)
                await video_lab.run_analysis(
                    session,
                    asset_id=asset_id,
                    publish_and_collect=publish,
                    clear_tracker=clear,
                    prefer_onnx=True,
                    job=running,
                    debug_mode=debug_mode,
                    test_start_datetime=test_start_datetime,
                    expected_results=expected_results,
                )
        except Exception:
            logger.exception("video_lab_background_failed job=%s", job_id)
            from app.domain.video_lab import analysis_lock

            analysis_lock.release(job_id)
            try:
                session_factory = get_session_factory()
                async with session_factory() as session:
                    failed = await video_lab.get_job(session, job_id)
                    if failed.status == "running":
                        failed.status = "failed"
                        failed.error_he = "הניתוח נכשל. נסו שוב או בדקו את קובץ הווידאו."
                        await session.commit()
            except Exception:
                logger.exception("video_lab_background_cleanup_failed job=%s", job_id)

    asyncio.create_task(_background())
    return video_lab.job_to_dict(job)


@router.post("/assets/{asset_id}/analyze")
async def analyze_asset(
    asset_id: str,
    request: Request,
    wait: bool = Query(
        default=False,
        description="If true, block until analysis completes (tests). UI should poll.",
    ),
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    _require_video_lab()
    return await start_analysis_for_asset(request=request, db=db, asset_id=asset_id, wait=wait)


@router.get("/jobs/{job_id}")
async def get_job(
    job_id: str,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    _require_video_lab()
    job = await video_lab.get_job(db, job_id)
    payload = video_lab.job_to_dict(job)
    if job.status == "completed":
        from app.core.errors import NotFoundError as _NF
        from app.domain.video_lab import benchmark_store

        try:
            run = await benchmark_store.get_run(db, job.id)
            reviews = await benchmark_store.get_run_reviews(db, job.id)
            bench = benchmark_store.run_to_dict(run, reviews)
            payload["benchmark"] = bench
            payload["benchmark_run_id"] = run.id
            summary = dict(payload.get("summary") or {})
            summary["benchmark"] = bench
            summary["track_gallery"] = bench["track_gallery"]
            payload["summary"] = summary
        except _NF:
            pass
    return payload


@router.get("/jobs/{job_id}/frames/{image_key}")
async def get_job_frame(
    job_id: str,
    image_key: str,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    _require_video_lab()
    job = await video_lab.get_job(db, job_id)
    path = video_lab.best_frame_path(job.id, image_key)
    if not path.is_file():
        raise NotFoundError("פריים לא נמצא")
    return FileResponse(path, media_type="image/jpeg")


@router.get("/jobs/{job_id}/tracks/{track_id}/image")
async def get_track_image(
    job_id: str,
    track_id: int,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    _require_video_lab()
    job = await video_lab.get_job(db, job_id)
    path = video_lab.track_image_path(job.id, track_id)
    if not path.is_file():
        raise NotFoundError("תמונת זיהוי לא נמצאה")
    return FileResponse(path, media_type="image/jpeg")


@router.get("/assets/{asset_id}/jobs")
async def list_jobs(
    asset_id: str,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    _require_video_lab()
    await video_lab.get_asset(db, asset_id)
    jobs = await video_lab.list_jobs_for_asset(db, asset_id)
    return [video_lab.job_to_dict(j) for j in jobs]


@router.get("/assets/{asset_id}/runs")
async def list_benchmark_runs(
    asset_id: str,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[dict[str, Any]]:
    _require_video_lab()
    await video_lab.get_asset(db, asset_id)
    from app.domain.video_lab import benchmark_store

    runs = await benchmark_store.list_runs_for_asset(db, asset_id)
    return [benchmark_store.run_history_item(r) for r in runs]


@router.get("/latest-successful-runs")
async def list_latest_successful_runs(
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Authoritative camera_id → latest successful AI Test run id (Events/Activity scope)."""
    _require_video_lab()
    from app.domain.video_lab import benchmark_store

    by_camera = await benchmark_store.latest_successful_run_ids_by_camera(db)
    return {"by_camera": by_camera}


@router.get("/runs/{run_id}")
async def get_benchmark_run(
    run_id: str,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    _require_video_lab()
    from app.domain.video_lab import benchmark_store

    run = await benchmark_store.get_run(db, run_id)
    reviews = await benchmark_store.get_run_reviews(db, run_id)
    return benchmark_store.run_to_dict(run, reviews)


@router.get("/runs/{run_id}/debug")
async def get_run_debug(
    run_id: str,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Developer-only AI Test debug bundle for a completed analysis run (same pipeline output)."""
    _require_video_lab()
    from app.domain.video_lab import benchmark_store

    run = await benchmark_store.get_run(db, run_id)
    job = await video_lab.get_job(db, run.job_id)
    summary = dict(job.summary_json or {})
    debug = summary.get("debug")
    if not isinstance(debug, dict):
        raise NotFoundError("אין נתוני ניתוח (debug) לריצה זו — הריצו מחדש במצב בדיקת דיוק")
    return {
        "run_id": run.id,
        "job_id": job.id,
        "asset_id": run.asset_id,
        "camera_id": run.camera_id,
        "debug_mode": bool(summary.get("debug_mode") or summary.get("correctness_mode")),
        "debug": debug,
        # Product layers from the same run (for expected-vs-actual / event markers)
        "events_created": summary.get("events_created"),
        "hits": summary.get("hits"),
        "rule_checks": summary.get("rule_checks"),
    }


@router.patch("/runs/{run_id}/tracks/{track_id}/review")
async def patch_track_review(
    run_id: str,
    track_id: int,
    body: dict[str, Any],
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    _require_video_lab()
    from app.domain.video_lab import benchmark_store

    status = str(body.get("review_status") or "").strip()
    return await benchmark_store.set_track_review(
        db,
        run_id=run_id,
        track_id=track_id,
        review_status=status,
    )


# ── Real-time simulation (Phase 1.6) ─────────────────────────────────────────


async def _release_stale_analysis_lock_if_needed() -> None:
    """If the global analysis lock points at a finished simulation, free it."""
    from app.domain.video_lab import analysis_lock
    from app.domain.video_lab import simulation as sim

    active = analysis_lock.active_job_id()
    if not active:
        return
    if sim.job_id_has_live_simulation(active):
        return
    logger.warning("releasing_stale_analysis_lock job=%s", active)
    analysis_lock.release(active)
    # Mark orphaned DB job finished so UI/history stay consistent.
    try:
        session_factory = get_session_factory()
        async with session_factory() as session:
            from app.adapters.models import VideoLabJob

            job = await session.get(VideoLabJob, active)
            if job is not None and job.status == "running":
                job.status = "completed"
                from datetime import UTC, datetime

                job.finished_at = datetime.now(UTC)
                await session.commit()
    except Exception:
        logger.exception("stale_job_mark_failed job=%s", active)


@router.post("/assets/{asset_id}/simulate")
async def start_asset_simulation(
    asset_id: str,
    request: Request,
    body: dict[str, Any] | None = None,
    _user: CurrentUser = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Start incremental real-time (or accelerated) simulation for an MP4 asset."""
    _require_video_lab()
    from datetime import UTC, datetime

    from app.domain.video_lab import analysis_lock
    from app.domain.video_lab import simulation as sim

    body = body or {}
    asset = await video_lab.get_asset(db, asset_id)
    # Previous sim may have finished without releasing the single-analysis lock.
    await _release_stale_analysis_lock_if_needed()
    job = await video_lab.create_running_job(db, asset_id=asset_id)
    pipeline = getattr(request.app.state, "detection_pipeline", None)
    if pipeline is None:
        analysis_lock.release(job.id)
        raise AppError("צינור זיהוי לא זמין", code="pipeline_unavailable", status_code=503)

    session_factory = get_session_factory()
    job_id = job.id

    async def publish_chunk(
        detections: list[dict[str, Any]], analysis_run_id: str, finalize: bool
    ) -> list[str]:
        ids = await pipeline.handle_batch(
            detections,
            once_per_track=True,
            metrics_scope="video_lab",
            analysis_run_id=analysis_run_id,
            finalize=False,
            allow_stale_expiry=False,
            emit_exit_rules=False,
        )
        if ids:
            async with session_factory() as session:
                for event_id in ids:
                    row = await session.get(Event, event_id)
                    if row is not None:
                        payload = dict(row.payload_json or {})
                        payload["source"] = "development_video"
                        payload["simulation"] = True
                        payload["video_lab_asset_id"] = asset_id
                        payload["video_lab_job_id"] = job_id
                        payload["simulation_session_id"] = analysis_run_id
                        row.payload_json = payload
                        await session.commit()
                        await broadcast_event_created(event_to_payload(row))
        return ids

    def clear_tracker(camera_id: str) -> None:
        tracker = getattr(request.app.state, "zone_tracker", None)
        if tracker is not None:
            tracker.clear_camera(camera_id)
        line_tracker = getattr(request.app.state, "line_tracker", None)
        if line_tracker is not None:
            line_tracker.clear_camera(camera_id)
        counters = getattr(request.app.state, "counters", None)
        if counters is not None:
            counters.clear()
        if hasattr(pipeline, "clear_run_dedupe"):
            pipeline.clear_run_dedupe()

    async def finalize_fn(camera_id: str, analysis_run_id: str) -> list[str]:
        return await pipeline.finalize_stream(
            camera_id,
            metrics_scope="video_lab",
            analysis_run_id=analysis_run_id,
            emit_exit_rules=False,
        )

    async def on_complete(sess: Any) -> None:
        analysis_lock.release(job_id)
        try:
            async with session_factory() as session:
                from app.adapters.models import VideoLabJob

                row = await session.get(VideoLabJob, job_id)
                if row is None:
                    return
                if sess.state.value == "failed":
                    row.status = "failed"
                    row.error_he = sess.error_he
                elif sess.state.value == "stopped":
                    row.status = "completed"
                else:
                    row.status = "completed"
                row.finished_at = datetime.now(UTC)
                row.event_ids_json = list(sess.event_ids)
                row.summary_json = {
                    **(row.summary_json or {}),
                    "simulation": True,
                    "simulation_session_id": sess.id,
                    "events_created": sess.events_count,
                    "detections_count": sess.detections_count,
                }
                await session.commit()
        except Exception:
            logger.exception("simulation_job_finalize_failed job=%s", job_id)

    try:
        # Prefer true shared pipeline (one decode + one YOLOX) when requested.
        enable_shared = bool(
            body.get("enable_semantic_shared")
            or body.get("enable_semantic_index")
        )
        session = await sim.start_simulation(
            asset=asset,
            job_id=job_id,
            publish_chunk=publish_chunk,
            clear_tracker=clear_tracker,
            finalize_fn=finalize_fn,
            on_complete=on_complete,
            mode=str(body.get("mode") or "realtime"),
            execution_provider=str(body.get("execution_provider") or "auto"),
            frame_stride=int(body.get("frame_stride") or 1),
            test_start_datetime=body.get("test_start_datetime"),
            prefer_onnx=True,
            enable_semantic_shared=enable_shared,
            semantic_index_policy=str(body.get("semantic_index_policy") or "efficient"),
            semantic_sample_interval_sec=float(body.get("semantic_sample_interval_sec") or 1.0),
        )
    except Exception:
        analysis_lock.release(job_id)
        raise
    return sim.session_to_dict(session)


@router.get("/simulate/{session_id}")
async def get_simulation(
    session_id: str,
    _user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_video_lab()
    from app.domain.video_lab import simulation as sim

    session = sim.get_session(session_id)
    if session is None:
        raise NotFoundError("סשן סימולציה לא נמצא")
    return sim.session_to_dict(session)


@router.post("/simulate/{session_id}/pause")
async def pause_simulation(
    session_id: str,
    _user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_video_lab()
    from app.domain.video_lab import simulation as sim

    session = sim.pause_session(session_id)
    if session is None:
        raise NotFoundError("סשן סימולציה לא נמצא")
    return sim.session_to_dict(session)


@router.post("/simulate/{session_id}/resume")
async def resume_simulation(
    session_id: str,
    _user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_video_lab()
    from app.domain.video_lab import simulation as sim

    session = sim.resume_session(session_id)
    if session is None:
        raise NotFoundError("סשן סימולציה לא נמצא")
    return sim.session_to_dict(session)


@router.post("/simulate/{session_id}/stop")
async def stop_simulation(
    session_id: str,
    request: Request,
    _user: CurrentUser = Depends(get_current_user),
) -> dict[str, Any]:
    _require_video_lab()
    from app.domain.video_lab import simulation as sim

    pipeline = getattr(request.app.state, "detection_pipeline", None)

    async def finalize_fn(camera_id: str, analysis_run_id: str) -> list[str]:
        if pipeline is None:
            return []
        return await pipeline.finalize_stream(
            camera_id,
            metrics_scope="video_lab",
            analysis_run_id=analysis_run_id,
            emit_exit_rules=False,
        )

    session = await sim.stop_session(session_id, finalize_fn=finalize_fn)
    if session is None:
        raise NotFoundError("סשן סימולציה לא נמצא")
    return sim.session_to_dict(session)
