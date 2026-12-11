"""Vector database configuration resolution (Qdrant Local vs Qdrant Server).

Phase 3.1 rules:
* Server is a locally hosted Qdrant (default http://127.0.0.1:6333). No cloud.
* The application NEVER silently falls back from Server to Local.
* Unit tests / isolated experiments keep using embedded Local (default when nothing is configured).
* After a verified migration, ``vector_db_primary.json`` (next to the semantic data) marks
  Server as the primary runtime store for the normal development runtime.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

DEFAULT_SERVER_URL = "http://127.0.0.1:6333"
PRIMARY_STATE_FILENAME = "vector_db_primary.json"
_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}
VALID_MODES = ("local", "server")


class VectorDbConfigError(ValueError):
    """Invalid or unsafe vector database configuration."""


@dataclass(frozen=True, slots=True)
class VectorDbConfig:
    mode: str  # "local" | "server"
    url: str | None
    api_key: str | None
    timeout_sec: float
    max_attempts: int
    local_path: str | None
    collection_suffix: str
    source: str  # where the mode decision came from

    def public_dict(self) -> dict[str, Any]:
        """Config safe to expose (no credentials)."""
        return {
            "mode": self.mode,
            "url": sanitize_url(self.url),
            "api_key_configured": bool(self.api_key),
            "timeout_sec": self.timeout_sec,
            "max_attempts": self.max_attempts,
            "local_path": self.local_path if self.mode == "local" else None,
            "collection_suffix": self.collection_suffix,
            "config_source": self.source,
        }


def sanitize_url(url: str | None) -> str | None:
    """Strip credentials / query from a URL before exposing it."""
    if not url:
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname or ""
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        netloc = host + (f":{parts.port}" if parts.port else "")
        return urlunsplit((parts.scheme, netloc, parts.path.rstrip("/"), "", ""))
    except Exception:
        return "<invalid-url>"


def _env_or_setting(env_name: str, attr: str, default: Any = None) -> Any:
    raw = os.environ.get(env_name)
    if raw is not None and raw.strip() != "":
        return raw.strip()
    try:
        from app.core.config import get_settings

        val = getattr(get_settings(), attr, None)
    except Exception:
        val = None
    if val is None or (isinstance(val, str) and val.strip() == ""):
        return default
    return val.strip() if isinstance(val, str) else val


def _as_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def primary_state_path() -> Path:
    from app.domain.semantic.paths import semantic_root

    return semantic_root() / PRIMARY_STATE_FILENAME


def read_primary_state() -> dict[str, Any] | None:
    try:
        p = primary_state_path()
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        return None
    return None


def write_primary_state(state: dict[str, Any]) -> Path:
    p = primary_state_path()
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)
    return p


def validate_server_url(url: str, *, allow_remote: bool) -> None:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise VectorDbConfigError(f"VL_QDRANT_URL is not a valid http(s) URL: {sanitize_url(url)}")
    host = (parts.hostname or "").lower()
    if host.endswith("cloud.qdrant.io"):
        raise VectorDbConfigError("Qdrant Cloud is not allowed - VisionLayer is local-only.")
    if host not in _LOOPBACK_HOSTS and not allow_remote:
        raise VectorDbConfigError(
            "Qdrant Server must be local (127.0.0.1/localhost). "
            "Set VL_QDRANT_ALLOW_REMOTE=true only for a trusted private network (e.g. compose network)."
        )


def resolve_vector_db_config(*, check_state_file: bool = True) -> VectorDbConfig:
    """Resolve effective vector database configuration (see module docstring)."""
    explicit_mode = _env_or_setting("VL_VECTOR_DB_MODE", "vector_db_mode")
    url = _env_or_setting("VL_QDRANT_URL", "qdrant_url")
    environment = str(_env_or_setting("VL_ENV", "environment", "development")).lower()

    source = "default"
    mode = "local"
    state = None
    if explicit_mode:
        mode = str(explicit_mode).lower()
        if mode not in VALID_MODES:
            raise VectorDbConfigError(
                f"VL_VECTOR_DB_MODE must be one of {VALID_MODES}, got {explicit_mode!r}"
            )
        source = "env:VL_VECTOR_DB_MODE"
    elif url:
        mode = "server"
        source = "env:VL_QDRANT_URL"
    elif check_state_file and environment != "test":
        state = read_primary_state()
        if state and str(state.get("primary", "")).lower() in VALID_MODES:
            mode = str(state["primary"]).lower()
            source = f"state_file:{PRIMARY_STATE_FILENAME}"
            if mode == "server" and not url:
                url = state.get("url") or None

    api_key = _env_or_setting("VL_QDRANT_API_KEY", "qdrant_api_key")
    timeout = float(_env_or_setting("VL_QDRANT_TIMEOUT_SEC", "qdrant_timeout_sec", 10.0))
    attempts = int(_env_or_setting("VL_QDRANT_MAX_ATTEMPTS", "qdrant_max_attempts", 3))
    suffix = str(_env_or_setting("VL_QDRANT_COLLECTION_SUFFIX", "qdrant_collection_suffix", "") or "")
    allow_remote = _as_bool(_env_or_setting("VL_QDRANT_ALLOW_REMOTE", "qdrant_allow_remote", False))
    if suffix and not suffix.replace("_", "").isalnum():
        raise VectorDbConfigError("VL_QDRANT_COLLECTION_SUFFIX may contain only letters, digits and '_'")

    local_path: str | None = None
    if mode == "server":
        url = str(url or DEFAULT_SERVER_URL)
        validate_server_url(url, allow_remote=allow_remote)
    else:
        url = None
        raw_path = _env_or_setting("VL_QDRANT_LOCAL_PATH", "qdrant_local_path")
        if raw_path:
            local_path = str(Path(str(raw_path)))
        else:
            from app.domain.semantic.paths import semantic_root

            local_path = str(semantic_root() / "qdrant")  # created lazily by the store itself

    return VectorDbConfig(
        mode=mode,
        url=url,
        api_key=str(api_key) if api_key else None,
        timeout_sec=max(1.0, timeout),
        max_attempts=max(1, min(attempts, 6)),
        local_path=local_path,
        collection_suffix=suffix,
        source=source,
    )


def collection_suffix() -> str:
    """Suffix appended to collection names (isolated test collections)."""
    suffix = str(_env_or_setting("VL_QDRANT_COLLECTION_SUFFIX", "qdrant_collection_suffix", "") or "")
    return suffix
