"""Single import point for the live RTSP pieces of the Vision boundary."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any


def _ensure_vision_path() -> None:
    edge_api = Path(__file__).resolve().parents[3]
    vision_root = edge_api.parent / "vision"
    if str(vision_root) not in sys.path:
        sys.path.insert(0, str(vision_root))


_ensure_vision_path()

import boundary  # noqa: E402  (official Vision façade)
from boundary import (  # noqa: E402,F401
    RtspUrlError,
    create_live_frame_processor,
    create_live_rtsp_source,
    mask_rtsp_url,
    parse_rtsp_url,
    probe_rtsp_stream,
    redact_text,
    rtsp_tooling,
)


def _rate_meter_cls():
    from sources.rtsp_live import RateMeter

    return RateMeter


RateMeter = _rate_meter_cls()


def connection_state_enum():
    from sources.rtsp_live import ConnectionState

    return ConnectionState


def rtsp_error_message_he(code: str) -> str:
    from sources.rtsp_live import ERROR_MESSAGES_HE

    return ERROR_MESSAGES_HE.get(code, ERROR_MESSAGES_HE["internal_error"])


def rtsp_probe_error_type():
    from sources.rtsp_live import RtspProbeError

    return RtspProbeError


def detector_info() -> dict[str, Any]:
    return boundary.get_frame_detector_info()
