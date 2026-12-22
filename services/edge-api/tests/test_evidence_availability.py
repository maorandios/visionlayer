"""Evidence availability reasons stay distinct from recording failure."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from httpx import AsyncClient

from app.adapters.db import get_session_factory
from app.adapters.models import Event, EventEvidence
from app.core.config import get_settings
from app.domain.evidence.availability import (
    legacy_reason_code,
    reason_code_for_status,
    unavailable_reason_for_camera,
)
from app.domain.evidence.buffer import recording_allowed


def test_seattle_recording_stays_unauthorized(monkeypatch):
    monkeypatch.setenv("VL_ENV", "production")
    monkeypatch.delenv("VL_EVIDENCE_FORCE", raising=False)
    get_settings.cache_clear()
    assert recording_allowed("cam_live_seattle_jackson") is False
    assert unavailable_reason_for_camera("cam_live_seattle_jackson") == "recording_not_authorized"
    get_settings.cache_clear()


def test_disabled_recording_is_not_a_generation_failure(monkeypatch):
    monkeypatch.setenv("VL_ENV", "production")
    monkeypatch.setenv("VL_EVIDENCE_RECORDING_ENABLED", "false")
    get_settings.cache_clear()
    assert unavailable_reason_for_camera("cam_lab_disabled") == "recording_disabled"
    assert reason_code_for_status("failed", "concat_failed", "cam_lab_disabled") == "evidence_failed"
    get_settings.cache_clear()
    monkeypatch.delenv("VL_EVIDENCE_RECORDING_ENABLED", raising=False)
    get_settings.cache_clear()


def test_historical_missing_buffer_maps_without_rewriting_policy(monkeypatch):
    monkeypatch.setenv("VL_ENV", "production")
    monkeypatch.delenv("VL_EVIDENCE_FORCE", raising=False)
    get_settings.cache_clear()
    assert (
        reason_code_for_status("unavailable", "no_rolling_buffer", "cam_live_seattle_jackson")
        == "recording_not_authorized"
    )
    event = Event(
        id="evt_hist",
        camera_id="cam_archive",
        type="line_cross",
        severity="warning",
        started_at=datetime.now(UTC),
        state="new",
    )
    assert legacy_reason_code(event) == "historical_no_video"
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_seattle_evidence_endpoint_reports_not_authorized(client: AsyncClient, auth_headers: dict, monkeypatch):
    monkeypatch.setenv("VL_ENV", "production")
    monkeypatch.delenv("VL_EVIDENCE_FORCE", raising=False)
    get_settings.cache_clear()
    async with get_session_factory()() as session:
        session.add(
            Event(
                id="evt_seattle_status",
                camera_id="cam_live_seattle_jackson",
                type="line_cross",
                severity="critical",
                object_class="car",
                started_at=datetime(2026, 12, 22, 6, 27, 16, 760180, tzinfo=UTC),
                state="new",
                message_he="חצייה",
                payload_json={},
                context_json={"object_family": "VEHICLE"},
            )
        )
        session.add(
            EventEvidence(
                event_id="evt_seattle_status",
                camera_id="cam_live_seattle_jackson",
                status="unavailable",
                failure_reason="no_rolling_buffer",
                requested_pre_sec=10,
                requested_post_sec=15,
                event_at=datetime(2026, 12, 22, 6, 27, 16, 760180, tzinfo=UTC),
            )
        )
        await session.commit()

    response = await client.get("/api/v1/events/evt_seattle_status/evidence", headers=auth_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "unavailable"
    assert body["reason_code"] == "recording_not_authorized"
    assert body["clip_available"] is False
    assert body["event_at"] == "2026-12-22T06:27:16.760180Z"
    assert body["failure_reason"] == "no_rolling_buffer"
    get_settings.cache_clear()
