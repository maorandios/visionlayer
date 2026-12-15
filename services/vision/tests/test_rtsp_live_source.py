"""Phase 3.3 - LiveRtspSource lifecycle tests (hermetic: a fake decoder child replaces ffmpeg).

The *real* supervisor, watchdog, kill-on-deadline, bounded queue, backoff and shutdown code runs;
only the child executable is substituted (a tiny Python script that emits raw BGR frames).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil
import pytest

from sources import rtsp_live
from sources.rtsp_live import ConnectionState, LiveRtspSource, RtspProbeError, StreamInfo

W, H = 32, 24
FAKE = "FAKE_FFMPEG"

FAKE_SCRIPT = r'''
import os, sys, time
mode = open(os.environ["VL_FAKE_MODE_FILE"]).read().split()
with open(os.environ["VL_FAKE_PID_FILE"], "a") as f:
    f.write(str(os.getpid()) + "\n")
W, H = %d, %d
kind = mode[0]
out = sys.stdout.buffer
if kind == "fail":
    sys.stderr.write(" ".join(mode[1:]) + "\n"); sys.stderr.flush()
    sys.exit(1)
if kind == "silent":
    time.sleep(3600)
fps = float(mode[1]) if len(mode) > 1 else 25.0
limit = int(mode[2]) if len(mode) > 2 else 0     # 0 = endless
i = 0
while True:
    out.write(bytes([i %% 251]) * (W * H * 3)); out.flush()
    i += 1
    if limit and i >= limit:
        if kind == "stall":
            time.sleep(3600)
        break
    time.sleep(1.0 / fps)
''' % (W, H)


class _Shim:
    """Proxy for the ``subprocess`` module that swaps the fake decoder in for ffmpeg."""

    def __init__(self, script: Path):
        self._script = script

    def Popen(self, cmd, *a, **kw):  # noqa: N802
        if cmd and cmd[0] == FAKE:
            cmd = [sys.executable, str(self._script)]
        return subprocess.Popen(cmd, *a, **kw)

    def __getattr__(self, name):
        return getattr(subprocess, name)


class Rig:
    def __init__(self, tmp: Path, monkeypatch):
        self.mode_file = tmp / "mode.txt"
        self.pid_file = tmp / "pids.txt"
        self.pid_file.write_text("")
        script = tmp / "fake_ffmpeg.py"
        script.write_text(FAKE_SCRIPT)
        monkeypatch.setenv("VL_FAKE_MODE_FILE", str(self.mode_file))
        monkeypatch.setenv("VL_FAKE_PID_FILE", str(self.pid_file))
        monkeypatch.setattr(rtsp_live, "subprocess", _Shim(script))
        self.probe_error: str | None = None
        self.probe_calls = 0

        def fake_probe(url, *, timeout=8.0, ffmpeg=None, ffprobe=None, on_child=None):
            self.probe_calls += 1
            if self.probe_error:
                raise RtspProbeError(self.probe_error, "")
            return StreamInfo(width=W, height=H, fps=25.0, codec="h264")

        monkeypatch.setattr(rtsp_live, "probe_stream", fake_probe)
        self.sources: list[LiveRtspSource] = []

    def mode(self, text: str) -> None:
        self.mode_file.write_text(text)

    def pids(self) -> list[int]:
        return [int(x) for x in self.pid_file.read_text().split()]

    def alive_pids(self) -> list[int]:
        return [p for p in self.pids() if psutil.pid_exists(p) and _is_python(p)]

    def make(self, **kw) -> LiveRtspSource:
        params = dict(
            detection_fps=5.0,
            connect_timeout_sec=1.5,
            read_timeout_sec=1.0,
            backoff_base_sec=0.1,
            backoff_cap_sec=0.4,
            offline_after_failures=2,
            ffmpeg_path=FAKE,
            ffprobe_path=FAKE,
        )
        params.update(kw)
        src = LiveRtspSource("cam_t", "rtsp://127.0.0.1:8554/cam01", **params)
        self.sources.append(src)
        return src

    def cleanup(self) -> None:
        for s in self.sources:
            s.stop(timeout=5)


def _is_python(pid: int) -> bool:
    try:
        return "python" in psutil.Process(pid).name().lower() and psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.Error:
        return False


@pytest.fixture
def rig(tmp_path, monkeypatch):
    r = Rig(tmp_path, monkeypatch)
    yield r
    r.cleanup()


def wait_for(pred, timeout=10.0, step=0.05):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(step)
    return pred()


def test_connects_and_delivers_frames_with_accurate_dimensions(rig):
    rig.mode("stream 25")
    src = rig.make()
    src.start()
    assert wait_for(lambda: src.state == ConnectionState.ONLINE)
    f = src.get_analysis_frame(3.0)
    assert f is not None
    assert (f.packet.width, f.packet.height) == (W, H)
    assert f.packet.image_bgr.shape == (H, W, 3)
    assert f.epoch == 1 and f.packet.wall_time_unix is not None
    snap = src.snapshot()
    assert snap["stream"]["width"] == W and snap["session_id"] and snap["source_id"] == "cam_t"
    assert snap["counters"]["received_frames"] >= 1


def test_detection_rate_is_decoupled_from_receive_rate(rig):
    rig.mode("stream 25")
    src = rig.make(detection_fps=5.0)
    src.start()
    assert wait_for(lambda: src.snapshot()["counters"]["received_frames"] >= 60, timeout=10)
    c = src.snapshot()["counters"]
    assert c["received_frames"] > c["selected_for_analysis"] * 2  # ~25 fps received vs ~5 fps selected
    assert c["skipped_by_rate"] > 0
    assert c["received_frames"] == c["decoded_frames"]
    assert src.latest_frame() is not None  # preview slot keeps the full-rate stream


def test_queue_is_bounded_and_drops_are_counted(rig):
    rig.mode("stream 25")
    src = rig.make(detection_fps=15.0, analysis_queue_max=2)  # nobody consumes
    src.start()
    assert wait_for(lambda: src.snapshot()["counters"]["dropped_frames"] > 3, timeout=10)
    assert src.queue_depth() <= 2
    first = src.get_analysis_frame(1.0)
    second = src.get_analysis_frame(1.0)
    assert first.seq < second.seq  # oldest frames were dropped, newest kept in order
    assert src.snapshot()["counters"]["selected_for_analysis"] > 3


def test_timestamps_monotonic_across_reconnect(rig):
    rig.mode("stream 25 20")  # first connection ends after 20 frames
    src = rig.make(detection_fps=25.0, analysis_queue_max=64)
    interruptions: list[int] = []
    src._on_interruption = interruptions.append
    src.start()
    assert wait_for(lambda: src.state == ConnectionState.ONLINE)
    rig.mode("stream 25")  # next connection is endless
    assert wait_for(lambda: src.snapshot()["epoch"] >= 2, timeout=12)
    time.sleep(0.5)
    frames = []
    # Bound the drain: after reconnect the stream is endless, so never wait for an empty queue.
    end = time.monotonic() + 2.0
    while time.monotonic() < end and len(frames) < 40:
        f = src.get_analysis_frame(0.1)
        if f is not None:
            frames.append(f)
    assert len(frames) > 5
    wall = [f.packet.wall_time_unix for f in frames]
    mono = [f.packet.timestamp_sec for f in frames]
    seqs = [f.seq for f in frames]
    assert wall == sorted(wall) and len(set(wall)) == len(wall)  # strictly increasing wall clock
    assert mono == sorted(mono)  # monotonic processing clock continues across reconnects
    assert seqs == sorted(seqs)
    assert interruptions == [1]
    assert {f.epoch for f in frames} <= {1, 2}


def test_stream_end_triggers_reconnect_and_recovers(rig):
    rig.mode("stream 25 15")
    src = rig.make()
    states: list[str] = []
    src._on_state = lambda old, new, info: states.append(new.value)
    src.start()
    assert wait_for(lambda: "reconnecting" in states, timeout=10)
    assert src.snapshot()["last_error"]["code"] in {"stream_ended", "decoder_error"}
    rig.mode("stream 25")
    assert wait_for(lambda: src.state == ConnectionState.ONLINE and src.snapshot()["epoch"] == 2, timeout=12)
    assert src.snapshot()["counters"]["reconnect_count"] >= 1
    assert src.snapshot()["last_error"] is None  # cleared once healthy
    assert states.count("online") == 2


def test_read_stall_is_killed_by_watchdog_without_orphans(rig):
    rig.mode("stall 25 5")  # 5 frames, then the decoder hangs forever (blocked native read)
    src = rig.make(read_timeout_sec=1.0)
    src.start()
    assert wait_for(lambda: src.state == ConnectionState.ONLINE)
    assert wait_for(lambda: src.state == ConnectionState.RECONNECTING, timeout=8)
    assert src.snapshot()["last_error"]["code"] == "read_stall"
    assert src.snapshot()["threads_alive"] == 2  # supervisor + watchdog only, no growth
    # keep stalling through a few cycles: killed children must never accumulate
    assert wait_for(lambda: len(rig.pids()) >= 3, timeout=15)
    assert len(rig.alive_pids()) <= 1
    assert src.snapshot()["threads_alive"] == 2
    t0 = time.monotonic()
    assert src.stop(timeout=5) is True
    assert time.monotonic() - t0 < 4
    assert wait_for(lambda: not rig.alive_pids(), timeout=3)


def test_connect_timeout_goes_offline_with_bounded_attempts(rig):
    rig.mode("silent")  # connects but never produces a frame
    src = rig.make(connect_timeout_sec=1.0, offline_after_failures=2)
    src.start()
    assert wait_for(lambda: src.state == ConnectionState.OFFLINE, timeout=15)
    assert src.snapshot()["last_error"]["code"] == "connect_timeout"
    assert src.snapshot()["consecutive_failures"] >= 2
    assert src.stop(timeout=5) is True
    assert wait_for(lambda: not rig.alive_pids(), timeout=3)


def test_unreachable_is_offline_then_recovers_without_restart(rig):
    rig.probe_error = "unreachable"
    src = rig.make(offline_after_failures=2)
    src.start()
    assert wait_for(lambda: src.state == ConnectionState.OFFLINE, timeout=10)
    assert src.snapshot()["last_error"]["code"] == "unreachable"
    assert "לא ניתן להתחבר" in src.snapshot()["last_error"]["message_he"]
    rig.probe_error = None
    rig.mode("stream 25")
    assert wait_for(lambda: src.state == ConnectionState.ONLINE, timeout=10)  # recovery, same object
    assert src.snapshot()["consecutive_failures"] == 0


def test_user_action_error_maps_to_error_state(rig):
    rig.probe_error = "auth_failed"
    src = rig.make()
    src.start()
    assert wait_for(lambda: src.state == ConnectionState.ERROR, timeout=8)
    assert src.snapshot()["last_error"]["code"] == "auth_failed"


def test_backoff_is_exponential_and_capped(rig):
    src = rig.make(backoff_base_sec=1.0, backoff_cap_sec=15.0)
    values = [src._backoff(n) for n in range(1, 10)]
    assert values[:5] == [1.0, 2.0, 4.0, 8.0, 15.0]
    assert max(values) == 15.0


def test_start_twice_never_creates_duplicate_workers(rig):
    rig.mode("stream 25")
    src = rig.make()
    src.start()
    src.start()
    src.start()
    assert wait_for(lambda: src.state == ConnectionState.ONLINE)
    time.sleep(0.5)
    assert src.snapshot()["threads_alive"] == 2
    assert len(rig.alive_pids()) == 1
    assert rig.probe_calls == 1


def test_clean_stop_releases_everything_and_is_idempotent(rig):
    rig.mode("stream 25")
    src = rig.make()
    before = threading.active_count()
    src.start()
    assert wait_for(lambda: src.state == ConnectionState.ONLINE)
    assert src.stop(timeout=5) is True
    assert src.state == ConnectionState.DISABLED
    assert src.latest_frame() is None and src.queue_depth() == 0
    assert src.snapshot()["threads_alive"] == 0
    assert wait_for(lambda: not rig.alive_pids(), timeout=3)
    assert src.stop(timeout=1) is True  # idempotent
    assert wait_for(lambda: threading.active_count() <= before, timeout=3)


def test_invalid_url_is_error_without_threads(rig):
    src = LiveRtspSource("cam_bad", "http://not-rtsp/x", ffmpeg_path=FAKE, ffprobe_path=FAKE)
    rig.sources.append(src)
    src.start()
    assert src.state == ConnectionState.ERROR
    assert src.snapshot()["last_error"]["code"] == "invalid_url"
    assert src.snapshot()["threads_alive"] == 0


def test_credentials_never_appear_in_snapshot_or_errors(rig):
    rig.mode("fail Server returned 401 Unauthorized for rtsp://admin:S3cretPw@127.0.0.1:8554/cam01")
    src = LiveRtspSource(
        "cam_c",
        "rtsp://admin:S3cretPw@127.0.0.1:8554/cam01",
        connect_timeout_sec=1.5,
        backoff_base_sec=0.1,
        backoff_cap_sec=0.2,
        ffmpeg_path=FAKE,
        ffprobe_path=FAKE,
        secrets=("admin", "S3cretPw"),
    )
    rig.sources.append(src)
    src.start()
    assert wait_for(lambda: (src.snapshot()["last_error"] or {}).get("code") == "auth_failed", timeout=8)
    blob = json.dumps(src.snapshot(), ensure_ascii=False)
    assert "S3cretPw" not in blob
    assert "admin:" not in blob
