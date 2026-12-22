"""Machine-readable evidence availability reasons.

Recording policy is evaluated separately from clip generation failure.
A camera that is intentionally not recorded is not a failed recording.
"""

from __future__ import annotations

from app.adapters.models import Event
from app.core.config import get_settings
from app.domain.evidence.buffer import buffer_registry, recording_allowed

REASON_RECORDING_DISABLED = "recording_disabled"
REASON_RECORDING_NOT_AUTHORIZED = "recording_not_authorized"
REASON_BUFFER_WARMING = "buffer_warming"
REASON_HISTORICAL_NO_VIDEO = "historical_no_video"
REASON_PENDING = "evidence_pending"
REASON_PROCESSING = "evidence_processing"
REASON_READY = "evidence_ready"
REASON_PARTIAL = "evidence_partial"
REASON_FAILED = "evidence_failed"
REASON_EXPIRED = "evidence_expired"


def public_live_recording_blocked(camera_id: str) -> bool:
    settings = get_settings()
    return camera_id.startswith("cam_live_seattle") and not settings.evidence_allow_public_live


def unavailable_reason_for_camera(camera_id: str) -> str:
    """Reason when no rolling buffer can supply a clip for a new event."""
    if public_live_recording_blocked(camera_id):
        return REASON_RECORDING_NOT_AUTHORIZED
    if not recording_allowed(camera_id):
        return REASON_RECORDING_DISABLED
    buf = buffer_registry().get(camera_id)
    if buf is None or buf.coverage()[0] is None:
        return REASON_BUFFER_WARMING
    return REASON_BUFFER_WARMING


def reason_code_for_status(status: str | None, failure_reason: str | None, camera_id: str) -> str | None:
    if status in {"pending", "recording"}:
        return REASON_PENDING
    if status == "processing":
        return REASON_PROCESSING
    if status == "ready":
        return REASON_READY
    if status == "partial":
        return REASON_PARTIAL
    if status == "expired":
        return REASON_EXPIRED
    if status == "failed":
        return REASON_FAILED
    if status != "unavailable":
        return failure_reason
    if failure_reason in {
        REASON_RECORDING_DISABLED,
        REASON_RECORDING_NOT_AUTHORIZED,
        REASON_BUFFER_WARMING,
        REASON_HISTORICAL_NO_VIDEO,
    }:
        return failure_reason
    # Historical rows used a generic missing-buffer code. Map by current policy
    # without rewriting the stored row.
    if public_live_recording_blocked(camera_id):
        return REASON_RECORDING_NOT_AUTHORIZED
    if failure_reason in {"no_rolling_buffer", "no_evidence_record", "buffer_stopped", None}:
        if not recording_allowed(camera_id):
            return REASON_RECORDING_DISABLED
        return REASON_BUFFER_WARMING
    return failure_reason or REASON_FAILED


def legacy_reason_code(event: Event) -> str:
    if event.clip_path:
        return REASON_READY
    if public_live_recording_blocked(event.camera_id):
        return REASON_RECORDING_NOT_AUTHORIZED
    return REASON_HISTORICAL_NO_VIDEO
