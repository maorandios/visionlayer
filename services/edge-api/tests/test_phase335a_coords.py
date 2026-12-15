"""Phase 3.3.5A — spatial coordinate round-trips (source ↔ normalized ↔ preview/letterbox)."""

from __future__ import annotations

from app.domain.spatial.coords import (
    FrameSize,
    LetterboxSpec,
    letterbox_to_source,
    normalized_to_pixel,
    normalized_to_preview,
    pixel_to_normalized,
    preview_to_normalized,
    roundtrip_ok,
    source_to_letterbox,
)


def _assert_close(a: tuple[float, float], b: tuple[float, float], atol: float = 1e-6) -> None:
    assert abs(a[0] - b[0]) <= atol and abs(a[1] - b[1]) <= atol, f"{a} != {b}"


def test_roundtrip_1920x1080() -> None:
    frame = FrameSize(1920, 1080)
    assert roundtrip_ok(960, 540, frame)
    assert roundtrip_ok(0, 0, frame)
    assert roundtrip_ok(1919, 1079, frame)
    nx, ny = pixel_to_normalized(960, 540, frame)
    assert abs(nx - 0.5) < 1e-9 and abs(ny - 0.5) < 1e-9


def test_roundtrip_1280x720() -> None:
    frame = FrameSize(1280, 720)
    assert roundtrip_ok(640, 360, frame)
    assert roundtrip_ok(100, 200, frame)


def test_roundtrip_640x480() -> None:
    frame = FrameSize(640, 480)
    assert roundtrip_ok(320, 240, frame)
    px, py = normalized_to_pixel(0.25, 0.75, frame)
    _assert_close((px, py), (160.0, 360.0))


def test_roundtrip_portrait_1080x1920() -> None:
    frame = FrameSize(1080, 1920)
    assert roundtrip_ok(540, 960, frame)
    assert roundtrip_ok(0, 0, frame)
    assert roundtrip_ok(1079, 1919, frame)


def test_letterbox_640_input_roundtrip() -> None:
    # 1920x1080 source into 640x640 letterbox (common YOLO square input)
    spec = LetterboxSpec(src_w=1920, src_h=1080, input_w=640, input_h=640)
    # Sample source points
    for sx, sy in [(0.0, 0.0), (960.0, 540.0), (1919.0, 1079.0), (100.0, 50.0)]:
        lx, ly = source_to_letterbox(sx, sy, spec)
        rx, ry = letterbox_to_source(lx, ly, spec)
        _assert_close((rx, ry), (sx, sy), atol=1e-5)
    # Resized dims fit inside 640 with top-left paste
    assert spec.resized_w <= 640 + 1e-6
    assert spec.resized_h <= 640 + 1e-6
    assert abs(spec.ratio - min(640 / 1080, 640 / 1920)) < 1e-9


def test_preview_640x360_and_resized_800x450_roundtrip() -> None:
    for preview_w, preview_h in [(640.0, 360.0), (800.0, 450.0)]:
        for nx, ny in [(0.0, 0.0), (0.5, 0.5), (1.0, 1.0), (0.25, 0.75)]:
            px, py = normalized_to_preview(nx, ny, preview_w=preview_w, preview_h=preview_h)
            rn_x, rn_y = preview_to_normalized(px, py, preview_w=preview_w, preview_h=preview_h)
            _assert_close((rn_x, rn_y), (nx, ny))
        # Pixel mid of preview maps to normalized mid
        mid = preview_to_normalized(preview_w / 2, preview_h / 2, preview_w=preview_w, preview_h=preview_h)
        _assert_close(mid, (0.5, 0.5))
