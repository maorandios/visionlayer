"""Local evidence storage diagnostics and optional retention."""

from __future__ import annotations

import shutil
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.models import Event, EventEvidence
from app.core.config import get_settings
from app.domain.evidence.buffer import buffer_registry
from app.domain.media.paths import clip_file, event_media_root, resolve_stored_media

_CLEANUP = {"runs": 0, "clips_expired": 0, "temp_removed": 0, "last_run_at": None}


def _dir_bytes(root: Path) -> int:
    total = 0
    if not root.is_dir():
        return 0
    for path in root.rglob("*"):
        if path.is_file():
            try:
                total += path.stat().st_size
            except OSError:
                continue
    return total


async def storage_diagnostics(session: AsyncSession) -> dict:
    settings = get_settings()
    media_root = event_media_root()
    usage = shutil.disk_usage(media_root)
    rows = (await session.execute(select(EventEvidence.status, func.count()).group_by(EventEvidence.status))).all()
    by_status = {str(status): int(count) for status, count in rows}
    clip_bytes = 0
    clip_count = 0
    seen: set[str] = set()
    evidence_rows = (await session.execute(select(EventEvidence))).scalars().all()
    for row in evidence_rows:
        path = resolve_stored_media(row.clip_path) if row.clip_path else None
        if path is not None:
            clip_count += 1
            clip_bytes += path.stat().st_size
            seen.add(str(path.resolve()))
    legacy_clips = 0
    if media_root.is_dir():
        for path in media_root.glob("*/clip.mp4"):
            key = str(path.resolve())
            if key in seen or not path.is_file():
                continue
            legacy_clips += 1
            clip_count += 1
            clip_bytes += path.stat().st_size
    buffers = buffer_registry().diagnostics()
    queue_depth = 0
    last_finalize_ms = None
    try:
        from app.domain.evidence.service import get_evidence_service

        service = get_evidence_service()
        if service is not None:
            queue_depth = service.queue_depth
            last_finalize_ms = service.last_finalize_ms
    except Exception:
        queue_depth = 0
    return {
        "clip_count": clip_count,
        "legacy_clip_count": legacy_clips,
        "clip_bytes": clip_bytes,
        "media_bytes": _dir_bytes(media_root),
        "buffer_bytes": buffers["bytes"],
        "buffers": buffers["cameras"],
        "disk_free_bytes": usage.free,
        "disk_total_bytes": usage.total,
        "pending": by_status.get("pending", 0) + by_status.get("recording", 0) + by_status.get("processing", 0),
        "failed": by_status.get("failed", 0),
        "partial": by_status.get("partial", 0),
        "ready": by_status.get("ready", 0),
        "expired": by_status.get("expired", 0),
        "by_status": by_status,
        "retention_enabled": settings.evidence_retention_enabled,
        "retention_days": settings.evidence_retention_days,
        "max_storage_bytes": settings.evidence_max_storage_bytes,
        "min_free_bytes": settings.evidence_min_free_bytes,
        "cleanup": dict(_CLEANUP),
        "queue_depth": queue_depth,
        "last_finalize_ms": last_finalize_ms,
    }


async def cleanup_expired_clips(session: AsyncSession, *, force: bool = False) -> dict:
    """Expire old clips only when retention is explicitly enabled. Event rows stay."""
    settings = get_settings()
    _CLEANUP["runs"] = int(_CLEANUP["runs"]) + 1
    _CLEANUP["last_run_at"] = datetime.now(UTC).isoformat()
    if not settings.evidence_retention_enabled and not force:
        return {"enabled": False, "expired": 0}
    cutoff = datetime.now(UTC) - timedelta(days=max(1, settings.evidence_retention_days))
    rows = (
        await session.execute(
            select(EventEvidence).where(
                EventEvidence.status.in_(["ready", "partial"]),
                EventEvidence.created_at < cutoff,
            )
        )
    ).scalars().all()
    expired = 0
    for row in rows:
        path = resolve_stored_media(row.clip_path) if row.clip_path else clip_file(row.event_id)
        if path is not None and path.is_file():
            path.unlink(missing_ok=True)
        row.status = "expired"
        row.clip_path = None
        row.failure_reason = "retention"
        event = await session.get(Event, row.event_id)
        if event is not None:
            event.clip_path = None
            if event.snapshot_path:
                event.media_status = "snapshot_only"
        expired += 1
    # Capacity and free-space pressure also remove the oldest eligible clips first.
    remaining = (
        await session.execute(
            select(EventEvidence)
            .where(EventEvidence.status.in_(["ready", "partial"]))
            .order_by(EventEvidence.created_at.asc())
        )
    ).scalars().all()
    clip_bytes = 0
    sized: list[tuple[EventEvidence, Path | None, int]] = []
    for row in remaining:
        path = resolve_stored_media(row.clip_path) if row.clip_path else clip_file(row.event_id)
        size = path.stat().st_size if path is not None and path.is_file() else 0
        clip_bytes += size
        sized.append((row, path, size))
    free = shutil.disk_usage(event_media_root()).free
    for row, path, size in sized:
        over_capacity = clip_bytes > settings.evidence_max_storage_bytes
        low_disk = free < settings.evidence_min_free_bytes
        if not over_capacity and not low_disk:
            break
        if path is not None and path.is_file():
            path.unlink(missing_ok=True)
        row.status = "expired"
        row.clip_path = None
        row.failure_reason = "storage_limit" if over_capacity else "disk_low"
        event = await session.get(Event, row.event_id)
        if event is not None:
            event.clip_path = None
            if event.snapshot_path:
                event.media_status = "snapshot_only"
        clip_bytes = max(0, clip_bytes - size)
        free += size
        expired += 1
    _CLEANUP["clips_expired"] = int(_CLEANUP["clips_expired"]) + expired
    await session.commit()
    return {"enabled": True, "expired": expired}


def cleanup_temp_files(max_age_sec: float = 3600) -> int:
    root = event_media_root()
    removed = 0
    cutoff = time.time() - max_age_sec
    if not root.is_dir():
        return 0
    for path in root.rglob("*.concat.txt"):
        try:
            if path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
                removed += 1
        except OSError:
            continue
    _CLEANUP["temp_removed"] = int(_CLEANUP["temp_removed"]) + removed
    return removed
