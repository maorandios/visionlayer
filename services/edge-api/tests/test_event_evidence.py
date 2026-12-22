"""Event Evidence 1.0 — buffer windows, lifecycle, auth, and storage policy."""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest
from httpx import AsyncClient

from app.adapters.db import get_session_factory
from app.adapters.models import Event, EventEvidence
from app.core.config import get_settings
from app.domain.evidence.buffer import CameraSegmentBuffer, buffer_registry, recording_allowed
from app.domain.evidence.ffmpeg_tools import concat_segments, ffmpeg_exe, probe_media
from app.domain.evidence.overlay import render_evidence_snapshot
from app.domain.evidence.service import EvidenceService, evidence_context
from app.domain.evidence.storage import cleanup_expired_clips
from app.domain.events.context import build_historical_context
from app.domain.media.paths import clip_file, event_media_dir
from app.domain.rules.engine import RuleMatch


def _make_ts(path: Path, seconds: float = 2.0, color: str = "black") -> None:
    ffmpeg = ffmpeg_exe()
    assert ffmpeg
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-f", "lavfi", "-i", f"color=c={color}:s=320x240:d={seconds}:r=10",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-f", "mpegts", str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=30)
    assert proc.returncode == 0, proc.stderr
    assert path.is_file() and path.stat().st_size > 0


def test_public_seattle_recording_stays_off(monkeypatch):
    monkeypatch.setenv("VL_ENV", "production")
    monkeypatch.delenv("VL_EVIDENCE_FORCE", raising=False)
    get_settings.cache_clear()
    assert recording_allowed("cam_live_seattle_jackson") is False
    get_settings.cache_clear()


def test_overlay_draws_trigger_and_line_on_same_frame():
    frame = np.zeros((120, 160, 3), dtype=np.uint8)
    drawn = render_evidence_snapshot(
        frame,
        {
            "bbox": [20, 30, 60, 90],
            "object_class": "person",
            "track_id": 7,
            "geometry_points": [[0.1, 0.5], [0.9, 0.5]],
            "direction": "a_to_b",
            "reference_point": [0.25, 0.75],
        },
    )
    assert drawn.shape == frame.shape
    assert int(drawn[30, 20].sum()) > 0
    assert int(drawn[60, 80].sum()) > 0
    assert int(frame.sum()) == 0


def test_historical_context_keeps_geometry_revision():
    match = RuleMatch(
        rule_id="r1",
        rule_name="כניסה",
        zone_id=None,
        duration_seconds=0,
        event_type="line_cross",
        severity="warning",
        message_he="חצייה",
        direction="a_to_b",
        line_id="ln1",
    )
    ctx = build_historical_context(
        camera_id="cam1",
        camera_name="מעבדה",
        match=match,
        rule_snap=None,
        object_class="person",
        object_family="person",
        zone_id=None,
        zone_name=None,
        line_id="ln1",
        line_name="קו",
        geometry_points=[[0.2, 0.2], [0.8, 0.8]],
        geometry_revision=3,
        direction="a_to_b",
        confirmation_reason=None,
        trajectory=None,
        trigger_at_iso="2026-12-22T00:00:00+00:00",
    )
    assert ctx["geometry_revision"] == 3
    assert ctx["geometry_points"] == [[0.2, 0.2], [0.8, 0.8]]


def test_concat_segments_makes_playable_mp4(tmp_path: Path):
    first = tmp_path / "a.ts"
    second = tmp_path / "b.ts"
    _make_ts(first, 1.0, "black")
    _make_ts(second, 1.0, "white")
    out = tmp_path / "clip.mp4"
    ok, mode = concat_segments([first, second], out)
    assert ok, mode
    info = probe_media(out)
    assert out.stat().st_size > 0
    assert info.get("duration_sec") is None or info["duration_sec"] >= 1.5


async def _event(session, event_id: str, camera_id: str, started: datetime, context: dict | None = None) -> Event:
    row = Event(
        id=event_id,
        camera_id=camera_id,
        rule_id="r-evidence",
        type="line_cross",
        severity="warning",
        object_class="person",
        track_id=4,
        zone_id=None,
        confidence=0.91,
        started_at=started,
        state="new",
        message_he="חציית קו",
        payload_json={"detection": {"bbox": [10, 10, 40, 50]}, "direction": "a_to_b", "line_id": "ln1"},
        context_json=context or {
            "camera_name": "מעבדה",
            "rule_name": "חצייה",
            "geometry_points": [[0.1, 0.5], [0.9, 0.5]],
            "geometry_revision": 2,
            "direction": "a_to_b",
        },
        media_status="snapshot_only",
        snapshot_path=f"{event_id}/snapshot.jpg",
    )
    session.add(row)
    await session.commit()
    return row


@pytest.mark.asyncio
async def test_evidence_lifecycle_partial_and_idempotent(client: AsyncClient, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("VL_EVIDENCE_BUFFER_DIR", str(tmp_path / "buffer"))
    monkeypatch.setenv("VL_EVIDENCE_PRE_SEC", "4")
    monkeypatch.setenv("VL_EVIDENCE_POST_SEC", "0.2")
    get_settings.cache_clear()
    camera_id = "cam_evidence_fixture"
    started = datetime.now(UTC)
    buf = CameraSegmentBuffer(camera_id, "rtsp://127.0.0.1/unused")
    first = tmp_path / "seg_000000.ts"
    _make_ts(first, 2.0)
    buf.add_closed_segment(first, started.timestamp() - 2.0, started.timestamp())
    buffer_registry().attach(buf)
    try:
        async with get_session_factory()() as session:
            await _event(session, "evt_evidence_partial", camera_id, started)
        service = EvidenceService(get_session_factory())
        await service.request_for_event("evt_evidence_partial")
        await service.request_for_event("evt_evidence_partial")
        await service._finalize("evt_evidence_partial")
        async with get_session_factory()() as session:
            row = await session.get(EventEvidence, "evt_evidence_partial")
            event = await session.get(Event, "evt_evidence_partial")
            assert row is not None
            assert row.status == "partial"
            assert row.context_json["geometry_revision"] == 2
            assert event is not None and event.clip_path
            assert clip_file("evt_evidence_partial").is_file()
            frozen = dict(row.context_json)
        async with get_session_factory()() as session:
            event = await session.get(Event, "evt_evidence_partial")
            assert event is not None
            event.context_json = {**event.context_json, "rule_name": "שונה", "geometry_points": [[0, 0], [1, 1]]}
            await session.commit()
            row = await session.get(EventEvidence, "evt_evidence_partial")
            assert row is not None
            assert row.context_json == frozen
    finally:
        buffer_registry().stop(camera_id)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_overlapping_events_keep_independent_clips(client: AsyncClient, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("VL_EVIDENCE_BUFFER_DIR", str(tmp_path / "buffer"))
    monkeypatch.setenv("VL_EVIDENCE_PRE_SEC", "2")
    monkeypatch.setenv("VL_EVIDENCE_POST_SEC", "0.2")
    get_settings.cache_clear()
    camera_id = "cam_evidence_overlap"
    base = datetime.now(UTC)
    buf = CameraSegmentBuffer(camera_id, "rtsp://127.0.0.1/unused")
    for index, color in enumerate(("black", "gray", "white")):
        path = tmp_path / f"seg_{index:06d}.ts"
        _make_ts(path, 2.0, color)
        start = base.timestamp() - 4 + index * 2
        buf.add_closed_segment(path, start, start + 2)
    buffer_registry().attach(buf)
    try:
        async with get_session_factory()() as session:
            await _event(session, "evt_overlap_a", camera_id, base - timedelta(seconds=1))
            await _event(session, "evt_overlap_b", camera_id, base)
        service = EvidenceService(get_session_factory())
        await service.request_for_event("evt_overlap_a")
        await service.request_for_event("evt_overlap_b")
        await service._finalize("evt_overlap_a")
        await service._finalize("evt_overlap_b")
        assert clip_file("evt_overlap_a").is_file()
        assert clip_file("evt_overlap_b").is_file()
        assert clip_file("evt_overlap_a").read_bytes() != b""
        async with get_session_factory()() as session:
            a = await session.get(EventEvidence, "evt_overlap_a")
            b = await session.get(EventEvidence, "evt_overlap_b")
            assert a is not None and b is not None
            assert a.event_id != b.event_id
            assert a.status in {"ready", "partial"}
            assert b.status in {"ready", "partial"}
    finally:
        buffer_registry().stop(camera_id)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_restart_marks_interrupted_recording_failed(client: AsyncClient):
    async with get_session_factory()() as session:
        await _event(session, "evt_restart", "cam_evidence_restart", datetime.now(UTC))
        session.add(
            EventEvidence(
                event_id="evt_restart",
                camera_id="cam_evidence_restart",
                status="recording",
                requested_pre_sec=10,
                requested_post_sec=15,
                context_json={"rule_name": "קפוא"},
            )
        )
        await session.commit()
    service = EvidenceService(get_session_factory())
    await service.recover_interrupted()
    async with get_session_factory()() as session:
        row = await session.get(EventEvidence, "evt_restart")
        event = await session.get(Event, "evt_restart")
        assert row is not None and row.status == "failed"
        assert row.failure_reason == "interrupted_by_restart"
        assert event is not None and event.message_he == "חציית קו"


@pytest.mark.asyncio
async def test_media_auth_range_and_path_traversal(client: AsyncClient, auth_headers: dict):
    event_id = "evt_media_guard"
    media = event_media_dir(event_id)
    media.mkdir(parents=True, exist_ok=True)
    clip = media / "clip.mp4"
    clip.write_bytes(b"0123456789abcdef")
    async with get_session_factory()() as session:
        row = await _event(session, event_id, "cam_media", datetime.now(UTC))
        row.clip_path = f"{event_id}/clip.mp4"
        row.media_status = "complete"
        await session.commit()

    denied = await client.get(f"/api/v1/events/{event_id}/clip")
    assert denied.status_code == 401
    ranged = await client.get(
        f"/api/v1/events/{event_id}/clip",
        headers={**auth_headers, "Range": "bytes=0-3"},
    )
    assert ranged.status_code in {200, 206}
    assert ranged.content[:4] == b"0123" or ranged.content == b"0123456789abcdef"
    evidence = await client.get(f"/api/v1/events/{event_id}/evidence", headers=auth_headers)
    assert evidence.status_code == 200
    download = await client.get(f"/api/v1/events/{event_id}/clip/download", headers=auth_headers)
    assert download.status_code == 200

    async with get_session_factory()() as session:
        row = await session.get(Event, event_id)
        assert row is not None
        row.clip_path = "../outside.mp4"
        await session.commit()
    outside = media.parent / "outside.mp4"
    outside.write_bytes(b"SECRET-OUTSIDE")
    traversal = await client.get(f"/api/v1/events/{event_id}/clip", headers=auth_headers)
    assert traversal.status_code == 404
    assert b"SECRET-OUTSIDE" not in traversal.content

    storage = await client.get("/api/v1/events/storage/diagnostics", headers=auth_headers)
    assert storage.status_code == 200
    body = storage.json()
    assert "disk_free_bytes" in body and "buffer_bytes" in body and body["retention_enabled"] is False
    cleanup = await client.post("/api/v1/events/storage/cleanup", headers=auth_headers)
    assert cleanup.status_code == 200
    assert cleanup.json()["enabled"] is False


@pytest.mark.asyncio
async def test_retention_expires_clip_and_keeps_event(client: AsyncClient, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("VL_EVENT_MEDIA_DIR", str(tmp_path / "event-media"))
    get_settings.cache_clear()
    event_id = "evt_retention"
    media = event_media_dir(event_id)
    media.mkdir(parents=True, exist_ok=True)
    clip = media / "clip.mp4"
    clip.write_bytes(b"clip-bytes")
    old = datetime.now(UTC) - timedelta(days=40)
    async with get_session_factory()() as session:
        row = await _event(session, event_id, "cam_retention", old)
        row.clip_path = f"{event_id}/clip.mp4"
        row.snapshot_path = f"{event_id}/snapshot.jpg"
        session.add(
            EventEvidence(
                event_id=event_id,
                camera_id="cam_retention",
                status="ready",
                clip_path=f"{event_id}/clip.mp4",
                requested_pre_sec=10,
                requested_post_sec=15,
                created_at=old,
                context_json={"rule_name": "נשמר"},
            )
        )
        await session.commit()
        result = await cleanup_expired_clips(session, force=True)
        assert result["expired"] >= 1
        evidence = await session.get(EventEvidence, event_id)
        event = await session.get(Event, event_id)
        assert evidence is not None and evidence.status == "expired"
        assert event is not None and event.message_he == "חציית קו"
        assert event.clip_path is None
    assert not clip.exists()
    get_settings.cache_clear()


def test_evidence_context_uses_frozen_event_fields():
    event = Event(
        id="evt_ctx",
        camera_id="cam",
        rule_id="r",
        type="line_cross",
        severity="warning",
        object_class="bus",
        track_id=9,
        confidence=0.8,
        started_at=datetime.now(UTC),
        state="new",
        payload_json={"detection": {"bbox": [1, 2, 3, 4]}, "intersection_point": [0.4, 0.5], "direction": "b_to_a"},
        context_json={"camera_name": "מצלמה", "rule_name": "חוק", "geometry_revision": 4, "object_family": "vehicle"},
    )
    ctx = evidence_context(event)
    assert ctx["track_id"] == 9
    assert ctx["geometry_revision"] == 4
    assert ctx["intersection_point"] == [0.4, 0.5]
    assert ctx["rule_name"] == "חוק"
