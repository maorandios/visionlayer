"""Phase 3.3 - RTSP URL validation, masking and redaction."""

from __future__ import annotations

import pytest

from sources.rtsp_url import RtspUrlError, mask_rtsp_url, parse_rtsp_url, redact_text


def test_parses_plain_and_credentialed_urls():
    p = parse_rtsp_url("rtsp://127.0.0.1:8554/cam01")
    assert (p.scheme, p.host, p.port, p.path_query) == ("rtsp", "127.0.0.1", 8554, "/cam01")
    assert p.username is None
    q = parse_rtsp_url("rtsp://user:p%40ss@cam.local/stream1?profile=main")
    assert q.username == "user" and q.password == "p@ss"
    assert q.without_credentials() == "rtsp://cam.local/stream1?profile=main"
    assert q.with_credentials("user", "p@ss") == "rtsp://user:p%40ss@cam.local/stream1?profile=main"


@pytest.mark.parametrize(
    "bad,code",
    [
        ("", "empty"),
        ("http://x/y", "scheme"),
        ("rtsp:///path", "host"),
        ("rtsp://host:99999/x", "malformed"),
        ("rtsp://host/ pa th", "bad_chars"),
        ("rtsp://host/" + "a" * 3000, "too_long"),
        ("file:///etc/passwd", "scheme"),
    ],
)
def test_rejects_invalid_urls_with_hebrew_message(bad, code):
    with pytest.raises(RtspUrlError) as ei:
        parse_rtsp_url(bad)
    assert ei.value.code == code
    assert any("\u0590" <= ch <= "\u05ff" for ch in ei.value.message_he)


def test_mask_hides_userinfo_and_query_values():
    m = mask_rtsp_url("rtsp://admin:hunter22@10.0.0.5:554/live?token=abc123&x=1")
    assert "admin" not in m and "hunter22" not in m and "abc123" not in m
    assert m == "rtsp://10.0.0.5:554/live?token=***&x=***"
    assert mask_rtsp_url("garbage") == "rtsp://***"


def test_redact_text_removes_credentials_everywhere():
    txt = "failed rtsp://admin:hunter22@10.0.0.5/live: bad user admin pw hunter22 enc hunter22"
    out = redact_text(txt, "admin", "hunter22")
    assert "hunter22" not in out and "admin" not in out
    assert "rtsp://***@10.0.0.5/live" in out
