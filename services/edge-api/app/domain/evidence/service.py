"""Asynchronous evidence lifecycle. Alerts never wait for clip completion."""

from __future__ import annotations

import asyncio
import logging
import shutil
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.adapters.models import Event, EventEvidence
from app.api.event_broadcast import broadcast_event_updated
from app.api.event_serializers import event_to_payload
from app.core.config import get_settings
from app.core.timestamps import assume_utc, to_utc_z
from app.domain.evidence.availability import reason_code_for_status, unavailable_reason_for_camera
from app.domain.evidence.buffer import buffer_registry
from app.domain.evidence.ffmpeg_tools import concat_segments, probe_media
from app.domain.evidence.storage import cleanup_temp_files
from app.domain.media.paths import clip_file, original_snapshot_file, relative_media_path

logger = logging.getLogger(__name__)

ACTIVE = {"pending", "recording", "processing"}
DONE = {"ready", "partial", "failed", "expired", "unavailable"}


def _aware(value: datetime | None) -> datetime | None:
    return assume_utc(value)


def evidence_context(event: Event) -> dict[str, Any]:
    payload = dict(event.payload_json or {})
    context = dict(event.context_json or {})
    detection = payload.get("detection") if isinstance(payload.get("detection"), dict) else {}
    bbox = detection.get("bbox") if isinstance(detection, dict) else None
    ref = payload.get("intersection_point") or payload.get("prev_point")
    if ref is None and isinstance(bbox, list) and len(bbox) == 4:
        ref = [(float(bbox[0]) + float(bbox[2])) / 2.0, float(bbox[3])]
    return {
        "event_id": event.id,
        "camera_id": event.camera_id,
        "camera_name": context.get("camera_name"),
        "rule_id": event.rule_id,
        "rule_name": context.get("rule_name") or payload.get("rule_name"),
        "scenario_id": context.get("scenario_id"),
        "event_at": to_utc_z(event.started_at) if event.started_at else None,
        "object_family": context.get("object_family") or payload.get("object_family"),
        "object_class": event.object_class,
        "track_id": event.track_id,
        "confidence": event.confidence,
        "bbox": bbox,
        "reference_point": ref,
        "intersection_point": payload.get("intersection_point"),
        "direction": context.get("direction") or payload.get("direction"),
        "geometry_points": context.get("geometry_points"),
        "geometry_revision": context.get("geometry_revision"),
        "zone_id": event.zone_id,
        "line_id": context.get("line_id") or payload.get("line_id"),
    }


class EvidenceService:
    def __init__(self, session_factory: Any) -> None:
        self.session_factory = session_factory
        self._queue: asyncio.Queue[str] = asyncio.Queue(maxsize=max(1, get_settings().evidence_queue_max))
        self._workers: list[asyncio.Task] = []
        self._queued: set[str] = set()
        self.queue_depth = 0
        self.last_finalize_ms: float | None = None

    async def start(self) -> None:
        if self._workers:
            return
        from app.domain.evidence.buffer import cleanup_orphan_segments

        cleanup_orphan_segments()
        await self.recover_interrupted()
        count = max(1, get_settings().evidence_worker_concurrency)
        self._workers = [asyncio.create_task(self._worker(), name=f"evidence-worker-{i}") for i in range(count)]

    async def stop(self) -> None:
        for task in self._workers:
            task.cancel()
        self._workers.clear()

    async def recover_interrupted(self) -> None:
        async with self.session_factory() as session:
            rows = (
                await session.execute(select(EventEvidence).where(EventEvidence.status.in_(list(ACTIVE))))
            ).scalars().all()
            for row in rows:
                path = clip_file(row.event_id)
                if path.is_file() and path.stat().st_size > 0:
                    row.status = "partial"
                    row.failure_reason = "recovered_after_restart"
                    row.clip_path = relative_media_path(row.event_id, "clip.mp4")
                else:
                    row.status = "failed"
                    row.failure_reason = "interrupted_by_restart"
            if rows:
                await session.commit()

    async def request_for_event(self, event_id: str) -> None:
        settings = get_settings()
        async with self.session_factory() as session:
            event = await session.get(Event, event_id)
            if event is None:
                return
            row = await session.get(EventEvidence, event_id)
            if row is not None and row.status in DONE | ACTIVE:
                return
            buf = buffer_registry().get(event.camera_id)
            ready_buffer = buf is not None and buf.coverage()[0] is not None
            status = "pending" if ready_buffer else "unavailable"
            reason = None if ready_buffer else unavailable_reason_for_camera(event.camera_id)
            original = original_snapshot_file(event.id)
            row = EventEvidence(
                event_id=event.id,
                camera_id=event.camera_id,
                status=status,
                snapshot_path=event.snapshot_path,
                original_snapshot_path=relative_media_path(event.id, "snapshot_original.jpg") if original.is_file() else None,
                requested_pre_sec=settings.evidence_pre_sec,
                requested_post_sec=settings.evidence_post_sec,
                event_at=_aware(event.started_at),
                failure_reason=reason,
                context_json=evidence_context(event),
            )
            session.add(row)
            payload = dict(event.payload_json or {})
            payload["evidence_status"] = status
            event.payload_json = payload
            await session.commit()
            await session.refresh(event)
            await broadcast_event_updated(event_to_payload(event))
        if status != "pending":
            return
        try:
            self._queue.put_nowait(event_id)
            self._queued.add(event_id)
            self.queue_depth = self._queue.qsize()
        except asyncio.QueueFull:
            await self._mark(event_id, "failed", "queue_full")

    async def _worker(self) -> None:
        while True:
            event_id = await self._queue.get()
            self.queue_depth = self._queue.qsize()
            try:
                await self._finalize(event_id)
            except Exception:
                logger.exception("evidence_finalize_failed event=%s", event_id)
                await self._mark(event_id, "failed", "finalize_exception")
            finally:
                self._queued.discard(event_id)
                self._queue.task_done()

    async def _finalize(self, event_id: str) -> None:
        settings = get_settings()
        started = asyncio.get_running_loop().time()
        async with self.session_factory() as session:
            row = await session.get(EventEvidence, event_id)
            event = await session.get(Event, event_id)
            if row is None or event is None:
                return
            if row.status in {"ready", "partial"} and row.clip_path:
                return
            row.status = "recording"
            await session.commit()
            event_at = _aware(row.event_at) or _aware(event.started_at) or datetime.now(UTC)
            camera_id = event.camera_id
            pre = float(row.requested_pre_sec)
            post = float(row.requested_post_sec)

        wait = (event_at + timedelta(seconds=post) - datetime.now(UTC)).total_seconds()
        if wait > 0:
            await asyncio.sleep(min(wait, post + 2))

        await self._mark(event_id, "processing", None)
        buf = buffer_registry().get(camera_id)
        if buf is None:
            await self._mark(event_id, "unavailable", "buffer_stopped")
            return
        try:
            free = shutil.disk_usage(clip_file(event_id).parent.parent).free
        except OSError:
            free = 0
        if free < settings.evidence_min_free_bytes:
            await self._mark(event_id, "failed", "disk_low")
            return

        window_start = event_at.timestamp() - pre
        window_end = event_at.timestamp() + post
        segments = buf.segments_overlapping(window_start, window_end)
        if not segments:
            await self._mark(event_id, "failed", "no_footage")
            return
        paths = [item.path for item in segments]
        buf.pin(paths)
        out = clip_file(event_id)
        try:
            ok, mode = await asyncio.to_thread(concat_segments, paths, out)
        finally:
            buf.unpin(paths)
        if not ok:
            await self._mark(event_id, "failed", mode or "concat_failed")
            return

        info = await asyncio.to_thread(probe_media, out)
        clip_start = datetime.fromtimestamp(segments[0].start_unix, UTC)
        clip_end = datetime.fromtimestamp(segments[-1].end_unix, UTC)
        available_pre = max(0.0, event_at.timestamp() - segments[0].start_unix)
        available_post = max(0.0, segments[-1].end_unix - event_at.timestamp())
        partial = available_pre + 0.75 < pre or available_post + 0.75 < post
        status = "partial" if partial else "ready"
        async with self.session_factory() as session:
            row = await session.get(EventEvidence, event_id)
            event = await session.get(Event, event_id)
            if row is None or event is None:
                return
            row.status = status
            row.clip_path = relative_media_path(event_id, "clip.mp4")
            row.available_pre_sec = round(available_pre, 3)
            row.available_post_sec = round(available_post, 3)
            row.clip_start_at = clip_start
            row.clip_end_at = clip_end
            probed = info.get("duration_sec")
            spanned = max(0.0, (clip_end - clip_start).total_seconds())
            row.duration_sec = probed if probed else round(spanned, 3)
            row.file_size = info.get("file_size") or out.stat().st_size
            row.codec = info.get("codec")
            row.width = info.get("width")
            row.height = info.get("height")
            row.failure_reason = "short_buffer" if partial else None
            event.clip_path = row.clip_path
            event.media_status = "complete" if status == "ready" else "partial"
            payload = dict(event.payload_json or {})
            payload.pop("clip_unavailable_reason", None)
            payload["evidence_status"] = status
            payload["evidence_mux"] = mode
            event.payload_json = payload
            await session.commit()
            await session.refresh(event)
            await broadcast_event_updated(event_to_payload(event))
        self.last_finalize_ms = (asyncio.get_running_loop().time() - started) * 1000.0
        cleanup_temp_files()

    async def _mark(self, event_id: str, status: str, reason: str | None) -> None:
        async with self.session_factory() as session:
            row = await session.get(EventEvidence, event_id)
            event = await session.get(Event, event_id)
            if row is None:
                return
            row.status = status
            if reason:
                row.failure_reason = reason
            if event is not None and status in {"failed", "unavailable"}:
                payload = dict(event.payload_json or {})
                payload["evidence_status"] = status
                payload["clip_unavailable_reason"] = reason or status
                event.payload_json = payload
            await session.commit()
            if event is not None and status in DONE:
                await session.refresh(event)
                await broadcast_event_updated(event_to_payload(event))


_SERVICE: EvidenceService | None = None


def get_evidence_service() -> EvidenceService | None:
    return _SERVICE


def set_evidence_service(service: EvidenceService | None) -> None:
    global _SERVICE
    _SERVICE = service


def evidence_to_dict(row: EventEvidence) -> dict[str, Any]:
    event_at = _aware(row.event_at)
    clip_start = _aware(row.clip_start_at)
    marker = None
    if event_at and clip_start:
        marker = max(0.0, (event_at - clip_start).total_seconds())
    reason_code = reason_code_for_status(row.status, row.failure_reason, row.camera_id)
    return {
        "event_id": row.event_id,
        "camera_id": row.camera_id,
        "status": row.status,
        "reason_code": reason_code,
        "clip_available": bool(row.clip_path) and row.status in {"ready", "partial"},
        "snapshot_path": row.snapshot_path,
        "original_snapshot_path": row.original_snapshot_path,
        "requested_pre_sec": row.requested_pre_sec,
        "requested_post_sec": row.requested_post_sec,
        "available_pre_sec": row.available_pre_sec,
        "available_post_sec": row.available_post_sec,
        "clip_start_at": to_utc_z(clip_start) if clip_start else None,
        "clip_end_at": to_utc_z(row.clip_end_at) if row.clip_end_at else None,
        "event_at": to_utc_z(event_at) if event_at else None,
        "event_marker_sec": marker,
        "duration_sec": row.duration_sec,
        "file_size": row.file_size,
        "codec": row.codec,
        "width": row.width,
        "height": row.height,
        "failure_reason": row.failure_reason,
        "context": dict(row.context_json or {}),
        "created_at": to_utc_z(row.created_at) if row.created_at else None,
    }
