"""FastAPI application factory."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

# Ensure models are registered on Base.metadata
import app.adapters.models
from app.adapters.db import get_engine, get_session_factory
from app.adapters.models import Event
from app.api.auth import router as auth_router
from app.api.cameras import router as cameras_router
from app.api.event_broadcast import broadcast_event_created
from app.api.event_broadcast import router as ws_router
from app.api.event_serializers import event_to_payload
from app.api.events import router as events_router
from app.api.dev_runtime import router as dev_runtime_router
from app.api.health import router as health_router
from app.api.lines import router as lines_router
from app.api.live import router as live_router
from app.api.metric_definitions import router as metric_definitions_router
from app.api.metric_preferences import router as metric_preferences_router
from app.api.metrics import router as metrics_router
from app.api.geometry import router as geometry_router
from app.api.rule_test import router as rule_test_router
from app.api.rules import router as rules_router
from app.api.simulate import router as simulate_router
from app.api.semantic import router as semantic_router
from app.api.video_lab import router as video_lab_router
from app.api.zones import router as zones_router
from app.bus.event_bus import bus
from app.core.bootstrap import ensure_bootstrap
from app.core.config import get_settings
from app.core.errors import register_exception_handlers
from app.core.logging import setup_logging
from app.domain.counters import CounterStore
from app.domain.metrics import MetricsEngine
from app.domain.pipeline.detection_pipeline import TOPIC_DETECTIONS, DetectionPipeline
from app.domain.rules.tracker import ZonePresenceTracker
from app.domain.spatial.line_tracker import LineCrossingTracker


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    setup_logging(settings.log_level)
    if settings.database_url.startswith("sqlite"):
        db_path = settings.database_url.split("///")[-1]
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)

    # Ensure schema exists (Alembic remains the migration source of truth)
    from app.adapters.db import Base

    engine = get_engine()
    session_factory = get_session_factory()

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        from app.domain.metrics.schema_upgrade import upgrade_analytics_schema

        await conn.run_sync(upgrade_analytics_schema)

    try:
        from app.domain.metrics import MetricsEngine as _MetricsEngine

        async with session_factory() as session:
            await _MetricsEngine(timezone=settings.metrics_timezone).close_open_coverage(session)
            await session.commit()
    except Exception:
        logging.getLogger(__name__).exception("metrics_coverage_close_failed")

    tracker = ZonePresenceTracker()
    line_tracker = LineCrossingTracker()
    counters = CounterStore()
    metrics = MetricsEngine(timezone=settings.metrics_timezone)
    pipeline = DetectionPipeline(
        session_factory,
        tracker=tracker,
        line_tracker=line_tracker,
        counters=counters,
        metrics=metrics,
    )
    app.state.detection_pipeline = pipeline
    app.state.zone_tracker = tracker
    app.state.line_tracker = line_tracker
    app.state.counters = counters
    app.state.metrics = metrics
    app.state.last_batch_event_ids = []

    # Reset global bus handlers to avoid duplicate subscriptions across reloads/tests
    bus._handlers.clear()

    async def on_detection(_topic: str, payload: Any) -> None:
        ids = await pipeline.handle(_topic, payload)
        app.state.last_batch_event_ids = ids
        if ids:
            async with session_factory() as session:
                for event_id in ids:
                    row = await session.get(Event, event_id)
                    if row is not None:
                        await broadcast_event_created(event_to_payload(row))

    bus.subscribe(TOPIC_DETECTIONS, on_detection)

    async with session_factory() as session:
        await ensure_bootstrap(session)

    # Index jobs that were running when the previous process stopped can never finish:
    # mark them failed (status only - vectors and index-state rows are preserved).
    try:
        from sqlalchemy import update

        from app.adapters.models import SemanticIndexState

        async with session_factory() as session:
            res = await session.execute(
                update(SemanticIndexState)
                .where(SemanticIndexState.status.in_(["indexing", "pending"]))
                .values(
                    status="failed",
                    error_he="האינדוקס הופסק בכיבוי/הפעלה מחדש של השרת - הריצו אינדוקס מחדש.",
                )
            )
            await session.commit()
            if res.rowcount:
                logging.getLogger(__name__).warning(
                    "semantic_interrupted_jobs_marked_failed count=%s", res.rowcount
                )
    except Exception:
        logging.getLogger(__name__).exception("semantic_interrupted_jobs_check_failed")

    evidence_service = None
    try:
        from app.domain.evidence.service import EvidenceService, set_evidence_service

        evidence_service = EvidenceService(session_factory)
        set_evidence_service(evidence_service)
        await evidence_service.start()
        app.state.evidence_service = evidence_service
    except Exception:
        logging.getLogger(__name__).exception("evidence_service_start_failed")
        evidence_service = None

    # Live RTSP cameras: restore enabled cameras (one worker per camera, never duplicated).
    live_manager = None
    if settings.is_feature_enabled("live_video"):
        try:
            from app.domain.live.manager import LiveCameraManager

            live_manager = LiveCameraManager(session_factory, pipeline, asyncio.get_running_loop())
            app.state.live_manager = live_manager
            restored = await live_manager.start_all_enabled()
            logging.getLogger(__name__).info("live_cameras_restored count=%s", restored)
        except Exception:
            logging.getLogger(__name__).exception("live_cameras_restore_failed")

    yield

    if live_manager is not None:
        try:
            await live_manager.shutdown()
        except Exception:
            logging.getLogger(__name__).exception("live_cameras_shutdown_failed")

    if evidence_service is not None:
        try:
            await evidence_service.stop()
            from app.domain.evidence.buffer import buffer_registry
            from app.domain.evidence.service import set_evidence_service

            buffer_registry().stop_all()
            set_evidence_service(None)
        except Exception:
            logging.getLogger(__name__).exception("evidence_service_stop_failed")

    # Graceful shutdown — release Qdrant lock, embeddings, semantic trackers/jobs.
    try:
        from app.domain.semantic import indexer as semantic_indexer
        from app.domain.semantic.detector_bridge import reset_detector, reset_tracker
        from app.domain.semantic.embeddings import reset_embedding_provider
        from app.domain.semantic.vector_store import reset_vector_store

        for job in list(semantic_indexer.list_jobs(limit=200)):
            if job.status in {"pending", "indexing"}:
                semantic_indexer.cancel_job(job.id)
        reset_tracker()
        reset_detector()
        reset_embedding_provider()
        reset_vector_store()
    except Exception:
        pass
    try:
        await engine.dispose()
    except Exception:
        pass


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan,
    )
    register_exception_handlers(app)
    origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(health_router)
    app.include_router(dev_runtime_router)
    app.include_router(ws_router)
    app.include_router(auth_router)
    app.include_router(live_router)
    app.include_router(cameras_router)
    app.include_router(zones_router)
    app.include_router(lines_router)
    app.include_router(rules_router)
    app.include_router(rule_test_router)
    app.include_router(geometry_router)
    app.include_router(events_router)
    app.include_router(metrics_router)
    app.include_router(metric_definitions_router)
    app.include_router(metric_preferences_router)
    app.include_router(simulate_router)
    app.include_router(video_lab_router)
    app.include_router(semantic_router)

    @app.get("/")
    async def root() -> dict:
        info = settings.public_info()
        info["version"] = "0.1.0"
        info["phase"] = "video-lab"
        return info

    return app


app = create_app()
