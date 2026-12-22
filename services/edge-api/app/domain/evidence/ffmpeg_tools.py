"""FFmpeg helpers for evidence segments and clips. No detector calls."""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)

_ENCODERS: set[str] | None = None


def ffmpeg_exe() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    repo = Path(__file__).resolve().parents[5]
    bundled = repo / "infra" / "mediamtx" / "bin" / "ffmpeg" / "ffmpeg.exe"
    if bundled.is_file():
        return str(bundled)
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def ffprobe_exe() -> str | None:
    ffmpeg = ffmpeg_exe()
    if ffmpeg:
        sibling = Path(ffmpeg).with_name("ffprobe.exe" if Path(ffmpeg).suffix.lower() == ".exe" else "ffprobe")
        if sibling.is_file():
            return str(sibling)
    return shutil.which("ffprobe")


def run_ffmpeg(cmd: list[str], timeout: float = 60) -> tuple[bool, str]:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, type(exc).__name__
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout or "")[:400]
    return True, ""


def available_encoders() -> set[str]:
    global _ENCODERS
    if _ENCODERS is not None:
        return _ENCODERS
    ffmpeg = ffmpeg_exe()
    if not ffmpeg:
        _ENCODERS = set()
        return _ENCODERS
    try:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
        text = proc.stdout or ""
    except (OSError, subprocess.TimeoutExpired):
        text = ""
    found: set[str] = set()
    for name in ("h264_nvenc", "h264_qsv", "h264_amf", "libx264"):
        if name in text:
            found.add(name)
    _ENCODERS = found
    return found


def _probe_with_ffmpeg(path: Path) -> dict:
    ffmpeg = ffmpeg_exe()
    if not ffmpeg or not path.is_file():
        return {"file_size": path.stat().st_size if path.is_file() else None}
    try:
        proc = subprocess.run(
            [ffmpeg, "-hide_banner", "-i", str(path)],
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {"file_size": path.stat().st_size}
    text = (proc.stderr or "") + (proc.stdout or "")
    duration = None
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if match:
        duration = int(match.group(1)) * 3600 + int(match.group(2)) * 60 + float(match.group(3))
    codec = None
    width = None
    height = None
    stream = re.search(r"Video:\s*([A-Za-z0-9_]+).*?(\d{2,5})x(\d{2,5})", text)
    if stream:
        codec = stream.group(1)
        width = int(stream.group(2))
        height = int(stream.group(3))
    return {
        "codec": codec,
        "width": width,
        "height": height,
        "duration_sec": duration,
        "file_size": path.stat().st_size,
    }


def probe_media(path: Path) -> dict:
    probe = ffprobe_exe()
    if not probe or not path.is_file():
        return _probe_with_ffmpeg(path)
    cmd = [
        probe,
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        "stream=codec_name,width,height,duration:format=duration,size",
        "-of",
        "json",
        str(path),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return _probe_with_ffmpeg(path)
    if proc.returncode != 0:
        return _probe_with_ffmpeg(path)
    try:
        payload = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        return _probe_with_ffmpeg(path)
    stream = (payload.get("streams") or [{}])[0]
    fmt = payload.get("format") or {}
    duration = stream.get("duration") or fmt.get("duration")
    size = fmt.get("size")
    info = {
        "codec": stream.get("codec_name"),
        "width": int(stream["width"]) if stream.get("width") else None,
        "height": int(stream["height"]) if stream.get("height") else None,
        "duration_sec": float(duration) if duration not in (None, "N/A") else None,
        "file_size": int(size) if size else path.stat().st_size,
    }
    if info["duration_sec"] is None or info["codec"] is None:
        fallback = _probe_with_ffmpeg(path)
        for key, value in fallback.items():
            if info.get(key) in (None, "") and value not in (None, ""):
                info[key] = value
    return info


def _encode_cmd(ffmpeg: str, listing: Path, out_path: Path, encoder: str) -> list[str]:
    cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-fflags", "+genpts",
        "-f", "concat", "-safe", "0", "-i", str(listing),
        "-an", "-movflags", "+faststart",
    ]
    if encoder == "h264_nvenc":
        cmd += ["-c:v", "h264_nvenc", "-preset", "p4", "-cq", "23", "-pix_fmt", "yuv420p"]
    else:
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p"]
    cmd.append(str(out_path))
    return cmd


def concat_segments(segments: list[Path], out_path: Path) -> tuple[bool, str]:
    """Remux MPEG-TS segments into a browser MP4. Stream-copy first, then hardware or software H.264."""
    ffmpeg = ffmpeg_exe()
    if not ffmpeg:
        return False, "ffmpeg_missing"
    if not segments:
        return False, "no_segments"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    listing = out_path.with_suffix(".concat.txt")
    lines = []
    for segment in segments:
        escaped = str(segment.resolve()).replace("\\", "/").replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    listing.write_text("\n".join(lines) + "\n", encoding="utf-8")
    copy_cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
        "-fflags", "+genpts",
        "-f", "concat", "-safe", "0", "-i", str(listing),
        "-c", "copy", "-an", "-movflags", "+faststart", str(out_path),
    ]
    ok, err = run_ffmpeg(copy_cmd, timeout=90)
    if ok and out_path.is_file() and out_path.stat().st_size > 0:
        info = probe_media(out_path)
        duration = info.get("duration_sec")
        if duration is None or float(duration) >= 0.2:
            listing.unlink(missing_ok=True)
            return True, "copy"
    encoders = available_encoders()
    order = [name for name in ("h264_nvenc", "libx264") if name in encoders or name == "libx264"]
    err2 = err
    for encoder in order:
        ok, err2 = run_ffmpeg(_encode_cmd(ffmpeg, listing, out_path, encoder), timeout=120)
        if ok and out_path.is_file() and out_path.stat().st_size > 0:
            listing.unlink(missing_ok=True)
            return True, encoder
    listing.unlink(missing_ok=True)
    out_path.unlink(missing_ok=True)
    return False, err2 or err or "concat_failed"
