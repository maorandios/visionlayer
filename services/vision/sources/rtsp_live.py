"""Continuous RTSP frame source (Phase 3.3).

Design goals
------------
* RTSP over TCP, H.264 decoding inside an **isolated, killable ffmpeg subprocess** that writes raw
  BGR frames to a pipe. Native decoder calls can never wedge the application: a watchdog thread kills
  the child when a connect/read deadline passes, which unblocks every blocking call at once
  (OpenCV's ``VideoCapture`` can block ~30 s and is not interruptible - Phase 3.2 finding).
* Fixed, bounded thread count per source: supervisor/reader + watchdog (+ one short-lived stderr
  drainer per connection that ends when the child dies). No thread is ever left behind by a stall.
* Bounded buffering: one "latest frame" slot (preview) and a small bounded analysis queue. When the
  consumer falls behind the oldest queued frame is dropped and counted.
* Capped exponential backoff reconnect; accurate connection states and error codes; clean stop.
* Credentials are only held in memory, never logged, and redacted from every error string.

The source runs on its own threads and does not need an event loop.
"""

from __future__ import annotations

import enum
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import numpy as np

from sources.base import FramePacket
from sources.rtsp_url import RtspUrlError, parse_rtsp_url, redact_text

logger = logging.getLogger("vision.rtsp")

_CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MAX_PIXELS = 4096 * 2304  # decoded-frame sanity bound (~28 MB per BGR frame)


class ConnectionState(str, enum.Enum):
    DISABLED = "disabled"
    CONNECTING = "connecting"
    ONLINE = "online"
    RECONNECTING = "reconnecting"
    OFFLINE = "offline"
    ERROR = "error"


# error code -> Hebrew, actionable. (Never contains the URL or credentials.)
ERROR_MESSAGES_HE: dict[str, str] = {
    "invalid_url": "כתובת ה-RTSP אינה תקינה. בדקו את הכתובת ונסו שוב.",
    "ffmpeg_missing": "רכיב הפענוח (ffmpeg) לא נמצא. הריצו infra\\mediamtx\\scripts\\dev_vcam_install.ps1 או הגדירו VL_FFMPEG_PATH.",
    "auth_failed": "המצלמה דחתה את שם המשתמש/הסיסמה. עדכנו את פרטי ההתחברות.",
    "stream_not_found": "המצלמה זמינה אך הזרם לא נמצא (נתיב שגוי או שהשידור הופסק). בדקו שהשידור פעיל.",
    "unreachable": "לא ניתן להתחבר למצלמה. בדקו שהמצלמה / שרת ה-RTSP פועלים ושהכתובת והפורט נכונים.",
    "connect_timeout": "המצלמה לא החזירה תמונה בזמן הצפוי. בדקו חיבור רשת ושהשידור פעיל.",
    "read_stall": "הזרם נעצר (לא התקבלו פריימים). מנסה להתחבר מחדש.",
    "stream_ended": "הזרם נותק על ידי המצלמה / השרת. מנסה להתחבר מחדש.",
    "decoder_error": "שגיאת פענוח וידאו. מנסה להתחבר מחדש.",
    "unsupported_stream": "הזרם אינו נתמך (קידוד/רזולוציה). נדרש וידאו H.264 תקין.",
    "internal_error": "שגיאה פנימית בקליטת המצלמה. מנסה שוב.",
}

# Errors that need user action (state ERROR) vs transient network issues (state OFFLINE).
USER_ACTION_ERRORS = frozenset({"invalid_url", "ffmpeg_missing", "auth_failed", "unsupported_stream"})


@dataclass(frozen=True)
class StreamInfo:
    width: int
    height: int
    fps: float | None
    codec: str | None


@dataclass(frozen=True)
class LiveFrame:
    seq: int  # per-source, strictly increasing, starts at 1
    epoch: int  # connection epoch (increments on every successful (re)connection)
    packet: FramePacket
    mono: float  # time.monotonic() when the frame was received
    selected_for_analysis: bool = False


class RateMeter:
    """Rolling event rate over a short window; bounded memory."""

    def __init__(self, window_sec: float = 5.0, maxlen: int = 512) -> None:
        self._w = float(window_sec)
        self._ts: deque[float] = deque(maxlen=maxlen)
        self._lock = threading.Lock()

    def mark(self, now: float | None = None) -> None:
        with self._lock:
            self._ts.append(time.monotonic() if now is None else now)

    def rate(self, now: float | None = None) -> float:
        n = time.monotonic() if now is None else now
        with self._lock:
            while self._ts and n - self._ts[0] > self._w:
                self._ts.popleft()
            if len(self._ts) < 2:
                return 0.0
            span = self._ts[-1] - self._ts[0]
            return round((len(self._ts) - 1) / span, 2) if span > 0 else 0.0

    def clear(self) -> None:
        with self._lock:
            self._ts.clear()


class RtspProbeError(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


# --------------------------------------------------------------------------- tooling lookup


def resolve_ffmpeg() -> str | None:
    env = os.environ.get("VL_FFMPEG_PATH")
    if env and Path(env).is_file():
        return env
    repo = Path(__file__).resolve().parents[3]
    for cand in (repo / "infra" / "mediamtx" / "bin" / "ffmpeg" / "ffmpeg.exe",
                 repo / "infra" / "mediamtx" / "bin" / "ffmpeg" / "ffmpeg"):
        if cand.is_file():
            return str(cand)
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:  # bundled with imageio-ffmpeg (an edge-api dependency)
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def resolve_ffprobe(ffmpeg: str | None) -> str | None:
    env = os.environ.get("VL_FFPROBE_PATH")
    if env and Path(env).is_file():
        return env
    if ffmpeg:
        sib = Path(ffmpeg).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
        if sib.is_file():
            return str(sib)
    return shutil.which("ffprobe")


def _classify_stderr(text: str) -> str | None:
    t = text.lower()
    if "401" in t or "unauthorized" in t or "authentication" in t or "403" in t:
        return "auth_failed"
    if "404" in t or "not found" in t:
        return "stream_not_found"
    if (
        "connection refused" in t
        or "timed out" in t
        or "no route" in t
        or "name or service" in t
        or "could not resolve" in t
        or "network is unreachable" in t
        or "error number -138" in t  # ffmpeg ETIMEDOUT on tcp connect
        or "error number -61" in t
        or "failed to resolve" in t
    ):
        return "unreachable"
    if "invalid data" in t or "error while decoding" in t:
        return "decoder_error"
    return None


# --------------------------------------------------------------------------- one-shot probe


def _run_bounded(cmd: list[str], timeout: float, *, on_child: Callable[[subprocess.Popen | None], None] | None = None) -> tuple[int | None, str, str]:
    """Run a child with a hard deadline; the child is killed on timeout. Returns (rc|None, out, err)."""
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=_CREATE_NO_WINDOW,
    )
    if on_child:
        on_child(proc)
    try:
        out, err = proc.communicate(timeout=timeout)
        return proc.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            out, err = proc.communicate(timeout=3)
        except Exception:
            out, err = b"", b""
        return None, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
    finally:
        if on_child:
            on_child(None)


def probe_stream(
    url: str,
    *,
    timeout: float = 8.0,
    ffmpeg: str | None = None,
    ffprobe: str | None = None,
    on_child: Callable[[subprocess.Popen | None], None] | None = None,
) -> StreamInfo:
    """Probe codec/resolution/fps through an isolated, deadline-bounded child process."""
    ff = ffmpeg or resolve_ffmpeg()
    fp = ffprobe or resolve_ffprobe(ff)
    if not ff and not fp:
        raise RtspProbeError("ffmpeg_missing")
    io_us = str(int(max(1.0, timeout - 1.0) * 1_000_000))
    if fp:
        cmd = [
            fp, "-v", "error", "-rtsp_transport", "tcp", "-timeout", io_us,
            "-select_streams", "v:0",
            "-show_entries", "stream=codec_name,width,height,r_frame_rate",
            "-of", "default=nw=1", url,
        ]
        rc, out, err = _run_bounded(cmd, timeout, on_child=on_child)
        if rc is None:
            raise RtspProbeError("connect_timeout")
        if rc != 0:
            code = _classify_stderr(err) or "unreachable"
            raise RtspProbeError(code, err.strip()[-300:])
        kv = dict(line.split("=", 1) for line in out.splitlines() if "=" in line)
        try:
            w, h = int(kv["width"]), int(kv["height"])
        except (KeyError, ValueError):
            raise RtspProbeError("unsupported_stream", out[-200:]) from None
        fps = None
        try:
            num, _, den = kv.get("r_frame_rate", "0/1").partition("/")
            fps = float(num) / float(den or 1) or None
        except (ValueError, ZeroDivisionError):
            fps = None
        codec = kv.get("codec_name")
    else:
        # ffmpeg-only fallback: parse the input banner ("Stream #0:0: Video: h264 ..., 1280x720 ..., 25 fps").
        cmd = [ff, "-hide_banner", "-rtsp_transport", "tcp", "-timeout", io_us, "-i", url]
        rc, out, err = _run_bounded(cmd, timeout, on_child=on_child)
        if rc is None:
            raise RtspProbeError("connect_timeout")
        m = re.search(r"Video:\s*(\w+).*?,\s*(\d{2,5})x(\d{2,5})", err)
        if not m:
            raise RtspProbeError(_classify_stderr(err) or "unreachable", err.strip()[-300:])
        codec, w, h = m.group(1), int(m.group(2)), int(m.group(3))
        fm = re.search(r"([\d.]+)\s*fps", err)
        fps = float(fm.group(1)) if fm else None
    if w < 16 or h < 16 or w * h > MAX_PIXELS:
        raise RtspProbeError("unsupported_stream", f"{w}x{h}")
    return StreamInfo(width=w, height=h, fps=fps, codec=codec)


# --------------------------------------------------------------------------- live source


class LiveRtspSource:
    """Supervised continuous RTSP source with bounded buffers and a kill-based watchdog."""

    source_kind = "rtsp"

    def __init__(
        self,
        camera_id: str,
        url: str,
        *,
        detection_fps: float = 5.0,
        connect_timeout_sec: float = 12.0,
        read_timeout_sec: float = 5.0,
        backoff_base_sec: float = 1.0,
        backoff_cap_sec: float = 15.0,
        offline_after_failures: int = 3,
        analysis_queue_max: int = 2,
        ffmpeg_path: str | None = None,
        ffprobe_path: str | None = None,
        on_state_change: Callable[[ConnectionState, ConnectionState, dict[str, Any]], None] | None = None,
        on_interruption: Callable[[int], None] | None = None,
        secrets: tuple[str | None, ...] = (),
    ) -> None:
        self.camera_id = camera_id
        self.source_id = camera_id
        self.session_id = uuid.uuid4().hex[:12]
        self._url = url
        self._secrets = secrets
        self._det_fps = max(0.2, float(detection_fps))
        self.connect_timeout = float(connect_timeout_sec)
        self.read_timeout = float(read_timeout_sec)
        self.backoff_base = float(backoff_base_sec)
        self.backoff_cap = float(backoff_cap_sec)
        self.offline_after = int(offline_after_failures)
        self.analysis_queue_max = max(1, int(analysis_queue_max))
        self._ffmpeg = ffmpeg_path or resolve_ffmpeg()
        self._ffprobe = ffprobe_path or resolve_ffprobe(self._ffmpeg)
        self._on_state = on_state_change
        self._on_interruption = on_interruption

        self._lock = threading.RLock()
        self._cond = threading.Condition(self._lock)
        self._stop = threading.Event()
        self._state = ConnectionState.DISABLED
        self._supervisor: threading.Thread | None = None
        self._watchdog: threading.Thread | None = None
        self._child: subprocess.Popen | None = None
        self._deadline: float | None = None
        self._deadline_reason: str | None = None
        self._killed_reason: str | None = None

        self._mono0 = time.monotonic()
        self._latest: LiveFrame | None = None
        self._queue: deque[LiveFrame] = deque()
        self._next_due = 0.0
        self._seq = 0
        self._epoch = 0
        self._last_wall = 0.0
        self._ever_online = False
        self._consecutive_failures = 0
        self._stream: StreamInfo | None = None
        self._last_frame_mono: float | None = None
        self._last_frame_wall: float | None = None
        self._last_error_code: str | None = None
        self._last_error_detail: str = ""
        self._last_error_at: float | None = None
        self._online_since_mono: float | None = None
        self._rx = RateMeter()
        self._counters = {
            "received_frames": 0,
            "decoded_frames": 0,
            "truncated_frames": 0,
            "selected_for_analysis": 0,
            "skipped_by_rate": 0,
            "dropped_frames": 0,
            "reconnect_count": 0,
            "connect_attempts": 0,
        }

    # ------------------------------------------------------------------ public API

    @property
    def state(self) -> ConnectionState:
        return self._state

    @property
    def detection_fps(self) -> float:
        return self._det_fps

    def set_detection_fps(self, fps: float) -> None:
        with self._lock:
            self._det_fps = max(0.2, float(fps))
            self._next_due = 0.0

    def start(self) -> None:
        with self._lock:
            if self._supervisor is not None and self._supervisor.is_alive():
                return  # never create a duplicate worker for this source
            self._stop.clear()
            try:
                parse_rtsp_url(self._url)
            except RtspUrlError:
                self._set_error("invalid_url", "")
                self._transition(ConnectionState.ERROR)
                return
            if not self._ffmpeg:
                self._set_error("ffmpeg_missing", "")
                self._transition(ConnectionState.ERROR)
                return
            self._mono0 = time.monotonic()
            self._transition(ConnectionState.CONNECTING)
            self._supervisor = threading.Thread(target=self._run, name=f"rtsp-{self.camera_id}", daemon=True)
            self._watchdog = threading.Thread(target=self._watch, name=f"rtsp-wd-{self.camera_id}", daemon=True)
            self._supervisor.start()
            self._watchdog.start()

    def stop(self, timeout: float = 8.0) -> bool:
        """Stop and release everything. Returns True when all threads/children are gone."""
        self._stop.set()
        self._kill_child()
        with self._cond:
            self._cond.notify_all()
        deadline = time.monotonic() + timeout
        for th in (self._supervisor, self._watchdog):
            if th is not None and th.is_alive() and th is not threading.current_thread():
                th.join(max(0.0, deadline - time.monotonic()))
        self._kill_child()
        alive = any(t is not None and t.is_alive() for t in (self._supervisor, self._watchdog))
        with self._lock:
            self._queue.clear()
            self._latest = None
            self._child = None
        self._rx.clear()
        self._transition(ConnectionState.DISABLED)
        return not alive

    def latest_frame(self) -> LiveFrame | None:
        with self._lock:
            return self._latest

    def get_analysis_frame(self, timeout: float = 0.5) -> LiveFrame | None:
        """Blocking pop of the oldest queued analysis frame (None on timeout/stop)."""
        end = time.monotonic() + timeout
        with self._cond:
            while not self._queue:
                remaining = end - time.monotonic()
                if remaining <= 0 or self._stop.is_set():
                    return None
                self._cond.wait(remaining)
            return self._queue.popleft()

    def queue_depth(self) -> int:
        with self._lock:
            return len(self._queue)

    def received_fps(self) -> float:
        return self._rx.rate()

    def snapshot(self) -> dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            lf = self._last_frame_mono
            c = dict(self._counters)
            st = self._stream
            return {
                "source_id": self.source_id,
                "session_id": self.session_id,
                "state": self._state.value,
                "epoch": self._epoch,
                "stream": None
                if st is None
                else {"width": st.width, "height": st.height, "fps": st.fps, "codec": st.codec},
                "received_fps": self._rx.rate(now),
                "queue_depth": len(self._queue),
                "queue_max": self.analysis_queue_max,
                "frame_age_sec": None if lf is None else round(now - lf, 3),
                "last_frame_unix": self._last_frame_wall,
                "online_for_sec": None
                if self._online_since_mono is None or self._state != ConnectionState.ONLINE
                else round(now - self._online_since_mono, 1),
                "detection_fps_target": self._det_fps,
                "consecutive_failures": self._consecutive_failures,
                "last_error": None
                if self._last_error_code is None
                else {
                    "code": self._last_error_code,
                    "message_he": ERROR_MESSAGES_HE.get(self._last_error_code, ERROR_MESSAGES_HE["internal_error"]),
                    "detail": self._last_error_detail,
                    "age_sec": None if self._last_error_at is None else round(now - self._last_error_at, 1),
                },
                "counters": c,
                "threads_alive": sum(
                    1 for t in (self._supervisor, self._watchdog) if t is not None and t.is_alive()
                ),
            }

    # ------------------------------------------------------------------ internals

    def _transition(self, new: ConnectionState) -> None:
        with self._lock:
            old = self._state
            if old == new:
                return
            self._state = new
            info = {"epoch": self._epoch, "error_code": self._last_error_code}
        if new != ConnectionState.ONLINE:
            with self._lock:
                self._online_since_mono = None
        logger.info("rtsp_state camera=%s %s->%s err=%s", self.camera_id, old.value, new.value, self._last_error_code)
        cb = self._on_state
        if cb is not None:
            try:
                cb(old, new, info)
            except Exception:
                logger.exception("rtsp_state_callback_failed camera=%s", self.camera_id)

    def _set_error(self, code: str, detail: str) -> None:
        with self._lock:
            self._last_error_code = code
            self._last_error_detail = redact_text(detail, *self._secrets)[-300:]
            self._last_error_at = time.monotonic()

    def _set_child(self, proc: subprocess.Popen | None) -> None:
        with self._lock:
            self._child = proc

    def _kill_child(self) -> None:
        with self._lock:
            proc = self._child
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except Exception:
                pass

    def _arm(self, seconds: float | None, reason: str | None) -> None:
        with self._lock:
            self._deadline = None if seconds is None else time.monotonic() + seconds
            self._deadline_reason = reason

    def _watch(self) -> None:
        """Kill the child whenever the armed connect/read deadline passes."""
        while not self._stop.wait(0.25):
            with self._lock:
                dl, reason = self._deadline, self._deadline_reason
            if dl is not None and time.monotonic() > dl:
                with self._lock:
                    self._killed_reason = reason
                    self._deadline = None
                self._kill_child()

    def _sleep(self, seconds: float) -> None:
        self._stop.wait(seconds)

    def _backoff(self, attempt: int) -> float:
        return min(self.backoff_cap, self.backoff_base * (2 ** max(0, attempt - 1)))

    def _full_url(self) -> str:
        return self._url

    def _run(self) -> None:
        try:
            self._loop()
        except Exception as exc:  # last-resort guard: never let the thread die silently
            logger.exception("rtsp_supervisor_crashed camera=%s", self.camera_id)
            self._set_error("internal_error", f"{type(exc).__name__}")
            self._transition(ConnectionState.ERROR)
        finally:
            self._kill_child()

    def _loop(self) -> None:
        attempt = 0
        while not self._stop.is_set():
            attempt += 1
            with self._lock:
                self._counters["connect_attempts"] += 1
            ok, was_streaming = self._connect_and_stream()
            if self._stop.is_set():
                break
            if was_streaming:
                attempt = 0  # a healthy session resets the backoff
                with self._lock:
                    self._counters["reconnect_count"] += 1
            if ok:
                continue
            code = self._last_error_code or "internal_error"
            with self._lock:
                self._consecutive_failures += 1
                fails = self._consecutive_failures
                ever = self._ever_online
            if code in USER_ACTION_ERRORS:
                self._transition(ConnectionState.ERROR)
            elif fails >= self.offline_after:
                self._transition(ConnectionState.OFFLINE)
            elif ever:
                self._transition(ConnectionState.RECONNECTING)
            else:
                self._transition(ConnectionState.CONNECTING)
            self._sleep(self._backoff(max(1, attempt)))
            if not self._stop.is_set() and self._state in (ConnectionState.OFFLINE, ConnectionState.ERROR):
                pass  # stay visible as offline/error while retrying with capped backoff

    def _connect_and_stream(self) -> tuple[bool, bool]:
        """One connection lifecycle. Returns (clean_end, was_streaming)."""
        url = self._full_url()
        with self._lock:
            self._killed_reason = None
        # 1) probe (deadline-bounded child) --------------------------------------------------
        self._arm(self.connect_timeout, "connect_timeout")
        try:
            info = probe_stream(
                url, timeout=min(9.0, self.connect_timeout - 2.0),
                ffmpeg=self._ffmpeg, ffprobe=self._ffprobe, on_child=self._set_child,
            )
        except RtspProbeError as exc:
            self._arm(None, None)
            if not self._stop.is_set():
                with self._lock:
                    killed = self._killed_reason
                self._set_error(killed or exc.code, exc.detail)
            return False, False
        except Exception as exc:
            self._arm(None, None)
            self._set_error("internal_error", f"{type(exc).__name__}: {exc}")
            return False, False
        if self._stop.is_set():
            return False, False
        with self._lock:
            self._stream = info

        # 2) spawn decoder -----------------------------------------------------------------
        w, h = info.width, info.height
        frame_bytes = w * h * 3
        io_us = str(int(self.read_timeout * 1_000_000))
        cmd = [
            self._ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
            "-rtsp_transport", "tcp", "-timeout", io_us,
            "-analyzeduration", "1000000", "-probesize", "500000",
            "-i", url, "-an", "-sn", "-dn",
            "-fps_mode", "passthrough", "-pix_fmt", "bgr24", "-f", "rawvideo", "pipe:1",
        ]
        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=1 << 20,
                creationflags=_CREATE_NO_WINDOW,
            )
        except OSError as exc:
            self._arm(None, None)
            self._set_error("ffmpeg_missing" if isinstance(exc, FileNotFoundError) else "internal_error", str(exc))
            return False, False
        self._set_child(proc)
        err_lines: deque[str] = deque(maxlen=20)

        def _drain() -> None:
            try:
                for raw in iter(proc.stderr.readline, b""):
                    err_lines.append(raw.decode("utf-8", "replace").strip())
            except Exception:
                pass

        drainer = threading.Thread(target=_drain, name=f"rtsp-err-{self.camera_id}", daemon=True)
        drainer.start()

        streamed = 0
        got_first = False
        wall_base = time.time()
        mono_base = time.monotonic()
        try:
            self._arm(self.connect_timeout, "connect_timeout")  # first frame deadline
            while not self._stop.is_set():
                arr = np.empty((h, w, 3), dtype=np.uint8)
                mv = memoryview(arr).cast("B")
                n = 0
                while n < frame_bytes:
                    k = proc.stdout.readinto(mv[n:])
                    if not k:
                        break
                    n += k
                if n < frame_bytes:
                    if n > 0:
                        with self._lock:
                            self._counters["truncated_frames"] += 1
                    break
                mono = time.monotonic()
                if not got_first:
                    got_first = True
                    with self._lock:
                        self._epoch += 1
                        self._consecutive_failures = 0
                        self._ever_online = True
                        self._online_since_mono = mono
                        self._last_error_code = None
                        self._last_error_detail = ""
                        self._next_due = 0.0
                    self._transition(ConnectionState.ONLINE)
                self._arm(self.read_timeout, "read_stall")
                streamed += 1
                self._on_frame(arr, w, h, mono, wall_base + (mono - mono_base))
        finally:
            self._arm(None, None)
            self._kill_child()
            try:
                proc.wait(timeout=3)
            except Exception:
                pass
            for pipe in (proc.stdout, proc.stderr):
                try:
                    pipe.close()
                except Exception:
                    pass
            drainer.join(timeout=2.0)
            self._set_child(None)

        if self._stop.is_set():
            return False, streamed > 0
        # classify why the connection ended
        with self._lock:
            killed = self._killed_reason
        stderr_text = "\n".join(err_lines)
        if killed == "connect_timeout" and not got_first:
            code = _classify_stderr(stderr_text) or "connect_timeout"
        elif killed == "read_stall":
            code = "read_stall"
        elif not got_first:
            code = _classify_stderr(stderr_text) or "unreachable"
        else:
            code = _classify_stderr(stderr_text) or "stream_ended"
        self._set_error(code, stderr_text)
        if got_first:
            # interruption of a live session: consumers must reset transient state
            self._transition(ConnectionState.RECONNECTING)
            cb = self._on_interruption
            if cb is not None:
                try:
                    cb(self._epoch)
                except Exception:
                    logger.exception("rtsp_interruption_callback_failed camera=%s", self.camera_id)
            with self._lock:
                self._queue.clear()
        return False, got_first

    def _on_frame(self, arr: np.ndarray, w: int, h: int, mono: float, wall: float) -> None:
        with self._cond:
            wall = max(wall, self._last_wall + 1e-6)  # wall clock never goes backwards
            self._last_wall = wall
            self._seq += 1
            seq = self._seq
            self._counters["received_frames"] += 1
            self._counters["decoded_frames"] += 1
            self._last_frame_mono = mono
            self._last_frame_wall = wall
            packet = FramePacket(
                frame_index=seq,
                timestamp_sec=mono - self._mono0,  # monotonic, continuous across reconnects
                image_bgr=arr,
                width=w,
                height=h,
                wall_time_unix=wall,
            )
            interval = 1.0 / self._det_fps
            tol = min(0.02, interval / 4.0)  # accept frames a hair early so jitter does not skip a slot
            due = mono + tol >= self._next_due
            frame = LiveFrame(seq=seq, epoch=self._epoch, packet=packet, mono=mono, selected_for_analysis=due)
            self._latest = frame
            if due:
                nxt = self._next_due + interval if self._next_due else mono + interval
                if nxt <= mono:  # fell a full interval behind schedule: re-anchor, never burst
                    nxt = mono + interval
                self._next_due = nxt
                self._counters["selected_for_analysis"] += 1
                if len(self._queue) >= self.analysis_queue_max:
                    self._queue.popleft()
                    self._counters["dropped_frames"] += 1
                self._queue.append(frame)
                self._cond.notify()
            else:
                self._counters["skipped_by_rate"] += 1
        self._rx.mark(mono)
