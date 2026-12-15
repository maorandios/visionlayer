"""RTSP camera configuration helpers: validation, encrypted storage, safe display."""

from __future__ import annotations

import os
from dataclasses import dataclass

from app.adapters.models import Camera
from app.core.errors import ValidationAppError
from app.core.secrets_box import decrypt_secret, encrypt_secret
from app.domain.live.vision_gateway import RtspUrlError, mask_rtsp_url, parse_rtsp_url

DEFAULT_DETECTION_FPS = float(os.environ.get("VL_LIVE_DEFAULT_DETECTION_FPS", "5"))
MIN_DETECTION_FPS = 0.5
MAX_DETECTION_FPS = 15.0


@dataclass(frozen=True)
class CameraConnection:
    """Decrypted connection material. Lives only in memory; ``url`` contains credentials."""

    url: str
    secrets: tuple[str | None, ...]
    detection_fps: float


def source_type(camera: Camera) -> str:
    if camera.rtsp_url_encrypted:
        return "rtsp"
    if camera.id.startswith("vcam_"):
        return "video_lab"
    return "other"


def is_rtsp(camera: Camera) -> bool:
    return bool(camera.rtsp_url_encrypted)


def effective_detection_fps(camera: Camera) -> float:
    v = camera.detection_fps if camera.detection_fps else DEFAULT_DETECTION_FPS
    return max(MIN_DETECTION_FPS, min(MAX_DETECTION_FPS, float(v)))


def validate_rtsp_input(url: str, username: str | None = None, password: str | None = None):
    """Validate user-provided RTSP input. Raises ValidationAppError with a safe Hebrew message."""
    try:
        return parse_rtsp_url(url)
    except RtspUrlError as exc:
        raise ValidationAppError(exc.message_he) from None


def apply_rtsp_config(
    camera: Camera,
    *,
    url: str | None,
    username: str | None,
    password: str | None,
    clear_credentials: bool = False,
) -> bool:
    """Store the URL (credential-free) and credentials (encrypted). Returns True if connection changed."""
    changed = False
    parsed = None
    if url is not None:
        parsed = validate_rtsp_input(url)
        new_enc = encrypt_secret(parsed.without_credentials())
        if decrypt_secret(camera.rtsp_url_encrypted) != parsed.without_credentials():
            changed = True
        camera.rtsp_url_encrypted = new_enc
    user = username if username not in (None, "") else (parsed.username if parsed else None)
    pwd = password if password not in (None, "") else (parsed.password if parsed else None)
    if clear_credentials:
        if camera.username_encrypted or camera.password_encrypted:
            changed = True
        camera.username_encrypted = None
        camera.password_encrypted = None
    if user is not None:
        camera.username_encrypted = encrypt_secret(user)
        changed = True
    if pwd is not None:
        camera.password_encrypted = encrypt_secret(pwd)
        changed = True
    return changed


def connection_for(camera: Camera) -> CameraConnection | None:
    base = decrypt_secret(camera.rtsp_url_encrypted)
    if not base:
        return None
    parsed = parse_rtsp_url(base)
    user = decrypt_secret(camera.username_encrypted)
    pwd = decrypt_secret(camera.password_encrypted)
    return CameraConnection(
        url=parsed.with_credentials(user, pwd),
        secrets=(user, pwd),
        detection_fps=effective_detection_fps(camera),
    )


def masked_url(camera: Camera) -> str | None:
    base = decrypt_secret(camera.rtsp_url_encrypted)
    return mask_rtsp_url(base) if base else None


def config_fingerprint(camera: Camera) -> str:
    """Changes whenever the connection target/credentials change (not detection fps)."""
    return "|".join(
        [
            camera.rtsp_url_encrypted or "",
            camera.username_encrypted or "",
            camera.password_encrypted or "",
        ]
    )
