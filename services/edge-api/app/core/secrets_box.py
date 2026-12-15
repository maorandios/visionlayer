"""Symmetric encryption for camera credentials stored in SQLite (Fernet / AES-128-CBC + HMAC).

Key: ``VL_CREDENTIAL_KEY`` (any string) when set, otherwise derived from ``VL_JWT_SECRET``.
Rotating the key makes stored credentials undecryptable (the camera then reports an
actionable auth/config error instead of leaking anything).
"""

from __future__ import annotations

import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings


def _fernet() -> Fernet:
    material = os.environ.get("VL_CREDENTIAL_KEY") or get_settings().jwt_secret
    key = base64.urlsafe_b64encode(hashlib.sha256(("vl-camera-credentials|" + material).encode()).digest())
    return Fernet(key)


def encrypt_secret(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_secret(token: str | None) -> str | None:
    if not token:
        return None
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return None
