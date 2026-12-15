"""RTSP URL validation, credential splitting and redaction (no I/O, no network).

Credentials are never kept in the stored URL and never appear in masked output.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote, unquote, urlsplit

RTSP_SCHEMES = frozenset({"rtsp", "rtsps"})
MAX_URL_LEN = 2048
_HOST_RE = re.compile(r"^[A-Za-z0-9._\-\[\]:%]+$")
_BAD_CHARS_RE = re.compile(r"[\s\x00-\x1f\x7f\"'<>\\^`{|}]")


class RtspUrlError(ValueError):
    """Invalid RTSP URL. ``message_he`` is safe to show to the user (never echoes secrets)."""

    def __init__(self, code: str, message_he: str) -> None:
        super().__init__(code)
        self.code = code
        self.message_he = message_he


@dataclass(frozen=True)
class ParsedRtspUrl:
    scheme: str
    host: str  # as written (IPv6 without brackets)
    port: int | None
    path_query: str  # "/path?query" or ""
    username: str | None  # decoded
    password: str | None  # decoded

    @property
    def netloc_host(self) -> str:
        h = f"[{self.host}]" if ":" in self.host and not self.host.startswith("[") else self.host
        return f"{h}:{self.port}" if self.port else h

    def without_credentials(self) -> str:
        return f"{self.scheme}://{self.netloc_host}{self.path_query}"

    def with_credentials(self, username: str | None = None, password: str | None = None) -> str:
        user = username if username is not None else self.username
        pwd = password if password is not None else self.password
        if not user:
            return self.without_credentials()
        auth = quote(user, safe="")
        if pwd:
            auth += ":" + quote(pwd, safe="")
        return f"{self.scheme}://{auth}@{self.netloc_host}{self.path_query}"


def parse_rtsp_url(url: str) -> ParsedRtspUrl:
    if not isinstance(url, str) or not url.strip():
        raise RtspUrlError("empty", "כתובת RTSP ריקה")
    url = url.strip()
    if len(url) > MAX_URL_LEN:
        raise RtspUrlError("too_long", "כתובת RTSP ארוכה מדי")
    if _BAD_CHARS_RE.search(url):
        raise RtspUrlError("bad_chars", "כתובת RTSP מכילה תווים לא חוקיים")
    try:
        parts = urlsplit(url)
        port = parts.port  # raises ValueError for invalid port
    except ValueError:
        raise RtspUrlError("malformed", "כתובת RTSP אינה תקינה (בדקו פורמט ופורט)") from None
    scheme = (parts.scheme or "").lower()
    if scheme not in RTSP_SCHEMES:
        raise RtspUrlError("scheme", "הכתובת חייבת להתחיל ב-rtsp://")
    host = parts.hostname or ""
    if not host or not _HOST_RE.match(host):
        raise RtspUrlError("host", "כתובת RTSP חסרה שם מארח (host) תקין")
    if port is not None and not (1 <= port <= 65535):
        raise RtspUrlError("port", "פורט RTSP חייב להיות בין 1 ל-65535")
    path_query = parts.path or ""
    if parts.query:
        path_query += "?" + parts.query
    username = unquote(parts.username) if parts.username else None
    password = unquote(parts.password) if parts.password else None
    return ParsedRtspUrl(
        scheme=scheme,
        host=host,
        port=port,
        path_query=path_query,
        username=username,
        password=password,
    )


def mask_rtsp_url(url: str) -> str:
    """Display-safe URL: no userinfo, query values hidden (they often carry tokens)."""
    try:
        p = parse_rtsp_url(url)
    except RtspUrlError:
        return "rtsp://***"
    base = f"{p.scheme}://{p.netloc_host}"
    if "?" in p.path_query:
        path, _, query = p.path_query.partition("?")
        keys = [kv.split("=", 1)[0] for kv in query.split("&") if kv]
        return f"{base}{path}?" + "&".join(f"{k}=***" for k in keys)
    return f"{base}{p.path_query}"


def redact_text(text: str, *secrets: str | None) -> str:
    """Remove credential material from free text (logs / ffmpeg stderr / error messages)."""
    out = text or ""
    # userinfo inside any rtsp URL
    out = re.sub(r"(rtsps?://)[^/@\s]+@", r"\1***@", out)
    for s in secrets:
        if s and len(s) >= 3:
            out = out.replace(s, "***").replace(quote(s, safe=""), "***")
    return out
