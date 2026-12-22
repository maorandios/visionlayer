"""Bounded per-camera rolling buffer of stream-copied MPEG-TS segments."""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from app.core.config import get_settings
from app.domain.evidence.ffmpeg_tools import ffmpeg_exe
from app.domain.media.paths import evidence_buffer_root

logger = logging.getLogger(__name__)
_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass
class SegmentRef:
    path: Path
    start_unix: float
    end_unix: float


class CameraSegmentBuffer:
    """One recorder process per camera. Disk failure stays inside this process."""

    def __init__(self, camera_id: str, rtsp_url: str) -> None:
        self.camera_id = camera_id
        self._url = rtsp_url
        self.dir = evidence_buffer_root() / camera_id.replace("/", "_").replace("\\", "_")
        self.dir.mkdir(parents=True, exist_ok=True)
        self._proc: subprocess.Popen | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._segments: dict[str, SegmentRef] = {}
        self._pins: set[str] = set()
        self.last_error: str | None = None
        self.started_at = time.time()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name=f"evidence-buffer-{self.camera_id}", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._kill()
        if self._thread:
            self._thread.join(timeout=4)
        self._cleanup(force_unpinned=False)

    def pin(self, paths: list[Path]) -> None:
        with self._lock:
            for path in paths:
                self._pins.add(str(path))

    def unpin(self, paths: list[Path]) -> None:
        with self._lock:
            for path in paths:
                self._pins.discard(str(path))

    def coverage(self) -> tuple[float | None, float | None]:
        with self._lock:
            if not self._segments:
                return None, None
            starts = [item.start_unix for item in self._segments.values()]
            ends = [item.end_unix for item in self._segments.values()]
            return min(starts), max(ends)

    def segments_overlapping(self, start_unix: float, end_unix: float) -> list[SegmentRef]:
        with self._lock:
            rows = [
                item
                for item in self._segments.values()
                if item.end_unix >= start_unix and item.start_unix <= end_unix and item.path.is_file()
            ]
        rows.sort(key=lambda item: item.start_unix)
        return rows

    def add_closed_segment(self, path: Path, start_unix: float, end_unix: float) -> None:
        """Register a finished segment. Used by recovery tests and local fixtures."""
        dest = self.dir / path.name
        if path.resolve() != dest.resolve():
            shutil.copy2(path, dest)
        with self._lock:
            self._segments[str(dest)] = SegmentRef(path=dest, start_unix=start_unix, end_unix=end_unix)

    def _next_segment_number(self) -> int:
        highest = -1
        if self.dir.is_dir():
            for path in self.dir.glob("seg_*.ts"):
                try:
                    highest = max(highest, int(path.stem.split("_")[1]))
                except (IndexError, ValueError):
                    continue
        return highest + 1

    def disk_bytes(self) -> int:
        total = 0
        if not self.dir.is_dir():
            return 0
        for path in self.dir.glob("*.ts"):
            try:
                total += path.stat().st_size
            except OSError:
                continue
        return total

    def _loop(self) -> None:
        backoff = 1.0
        while not self._stop.is_set():
            if not self._spawn():
                self._stop.wait(backoff)
                backoff = min(8.0, backoff * 2)
                continue
            backoff = 1.0
            while not self._stop.is_set() and self._proc and self._proc.poll() is None:
                self._refresh()
                self._cleanup(force_unpinned=False)
                self._stop.wait(0.5)
            self._refresh()
            if not self._stop.is_set():
                self.last_error = "recorder_exited"
                logger.warning("evidence_recorder_exited camera=%s", self.camera_id)

    def _spawn(self) -> bool:
        ffmpeg = ffmpeg_exe()
        if not ffmpeg:
            self.last_error = "ffmpeg_missing"
            return False
        settings = get_settings()
        try:
            free = shutil.disk_usage(self.dir).free
        except OSError:
            free = 0
        if free < settings.evidence_min_free_bytes:
            self.last_error = "disk_low"
            return False
        pattern = str(self.dir / "seg_%06d.ts")
        cmd = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
            "-rtsp_transport", "tcp", "-timeout", "5000000",
            "-i", self._url, "-an", "-c:v", "copy",
            "-f", "segment",
            "-segment_time", str(max(1.0, settings.evidence_segment_sec)),
            "-segment_start_number", str(self._next_segment_number()),
            "-reset_timestamps", "1",
            "-segment_format", "mpegts",
            pattern,
        ]
        try:
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=_CREATE_NO_WINDOW,
            )
        except OSError as exc:
            self.last_error = type(exc).__name__
            return False
        self.last_error = None
        return True

    def _kill(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()

    def _refresh(self) -> None:
        now = time.time()
        files = sorted(self.dir.glob("seg_*.ts"), key=lambda p: p.stat().st_mtime if p.exists() else 0)
        with self._lock:
            for index, path in enumerate(files):
                key = str(path)
                try:
                    mtime = path.stat().st_mtime
                    size = path.stat().st_size
                except OSError:
                    continue
                if size <= 0:
                    continue
                existing = self._segments.get(key)
                if existing is None:
                    start = mtime - max(0.4, get_settings().evidence_segment_sec)
                    if self._segments:
                        prev_end = max(item.end_unix for item in self._segments.values())
                        start = min(start, prev_end)
                    existing = SegmentRef(path=path, start_unix=start, end_unix=mtime)
                    self._segments[key] = existing
                growing = index == len(files) - 1 and self._proc is not None and self._proc.poll() is None
                existing.end_unix = now if growing else max(existing.end_unix, mtime)
            stale = [key for key, item in self._segments.items() if not item.path.is_file()]
            for key in stale:
                self._segments.pop(key, None)

    def _cleanup(self, *, force_unpinned: bool) -> None:
        settings = get_settings()
        cutoff = time.time() - max(settings.evidence_buffer_sec, settings.evidence_pre_sec + 4)
        with self._lock:
            items = list(self._segments.values())
            pins = set(self._pins)
        for item in items:
            if item.end_unix >= cutoff and not force_unpinned:
                continue
            if str(item.path) in pins:
                continue
            try:
                item.path.unlink(missing_ok=True)
            except OSError:
                continue
            with self._lock:
                self._segments.pop(str(item.path), None)


class BufferRegistry:
    def __init__(self) -> None:
        self._buffers: dict[str, CameraSegmentBuffer] = {}
        self._lock = threading.Lock()

    def start(self, camera_id: str, rtsp_url: str) -> CameraSegmentBuffer:
        with self._lock:
            current = self._buffers.get(camera_id)
            if current is not None:
                return current
            buf = CameraSegmentBuffer(camera_id, rtsp_url)
            self._buffers[camera_id] = buf
        buf.start()
        return buf

    def stop(self, camera_id: str) -> None:
        with self._lock:
            buf = self._buffers.pop(camera_id, None)
        if buf is not None:
            buf.stop()

    def attach(self, buf: CameraSegmentBuffer) -> None:
        with self._lock:
            self._buffers[buf.camera_id] = buf

    def get(self, camera_id: str) -> CameraSegmentBuffer | None:
        with self._lock:
            return self._buffers.get(camera_id)

    def stop_all(self) -> None:
        with self._lock:
            items = list(self._buffers.values())
            self._buffers.clear()
        for buf in items:
            buf.stop()

    def diagnostics(self) -> dict:
        with self._lock:
            buffers = list(self._buffers.values())
        return {
            "cameras": [
                {
                    "camera_id": buf.camera_id,
                    "bytes": buf.disk_bytes(),
                    "segments": len(list(buf.dir.glob("seg_*.ts"))) if buf.dir.is_dir() else 0,
                    "last_error": buf.last_error,
                    "coverage": buf.coverage(),
                }
                for buf in buffers
            ],
            "bytes": sum(buf.disk_bytes() for buf in buffers),
        }


_REGISTRY = BufferRegistry()


def buffer_registry() -> BufferRegistry:
    return _REGISTRY


def cleanup_orphan_segments() -> int:
    """Remove leftover rolling-buffer segments from a previous process. Event media is untouched."""
    root = evidence_buffer_root()
    removed = 0
    if not root.is_dir():
        return 0
    for path in root.rglob("seg_*.ts"):
        try:
            path.unlink(missing_ok=True)
            removed += 1
        except OSError:
            continue
    return removed


def recording_allowed(camera_id: str) -> bool:
    settings = get_settings()
    if os.environ.get("VL_ENV", "").lower() == "test" and os.environ.get("VL_EVIDENCE_FORCE") != "1":
        return False
    if not settings.evidence_recording_enabled:
        return False
    if camera_id.startswith("cam_live_seattle") and not settings.evidence_allow_public_live:
        return False
    return True
