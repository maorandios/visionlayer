"""Phase 3.2 virtual-camera verification harness (dev tool, no VisionLayer imports).

Run with the edge-api venv (has opencv + psutil):
  services\\edge-api\\.venv\\Scripts\\python.exe infra\\mediamtx\\scripts\\vcam_verify.py stream --seconds 300 --out run\\verify_stream.json
  services\\edge-api\\.venv\\Scripts\\python.exe infra\\mediamtx\\scripts\\vcam_verify.py failure --out run\\verify_failure.json

stream  : two independent RTSP clients (OpenCV/FFmpeg decode + ffmpeg CLI) for N seconds while
          sampling MediaMTX / publisher CPU+RAM; arrival-time fps, gaps, source-frame-index
          continuity across loop boundaries (decoded frames matched to the source MP4).
failure : publisher kill/restart and MediaMTX kill/restart with a reconnecting reader.
"""
import argparse
import faulthandler
import json
import os
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

# VCAM_CLIENT_TIMEOUT_US: optional socket I/O timeout for the OpenCV client (default OpenCV open timeout is 30 s).
_to = os.environ.get("VCAM_CLIENT_TIMEOUT_US")
os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = "rtsp_transport;tcp" + (f"|timeout;{_to}" if _to else "")
import cv2  # noqa: E402
import numpy as np  # noqa: E402
import psutil  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
RUN = ROOT / "run"
FFMPEG = ROOT / "bin" / "ffmpeg" / "ffmpeg.exe"
FFPROBE = ROOT / "bin" / "ffmpeg" / "ffprobe.exe"
URL = "rtsp://127.0.0.1:8554/cam01"
SOURCE = REPO / "data" / "test-videos" / "vlab_d7ea01bad217.mp4"
SCRIPTS = ROOT / "scripts"


def owned_pid(name):
    f = RUN / f"{name}.pid.json"
    try:
        pid = int(json.loads(f.read_text(encoding="utf-8-sig"))["pid"])
        return pid if psutil.pid_exists(pid) else None
    except Exception:
        return None


def ps1(script, *args, timeout=120):
    # Output goes to a FILE, not a pipe: the start scripts spawn long-lived children that inherit
    # the handles, and a pipe would never reach EOF (communicate() would hang).
    t0 = time.perf_counter()
    of = RUN / "_ps1_out.txt"
    with open(of, "w") as fh:
        r = subprocess.run(["powershell", "-NoProfile", "-File", str(SCRIPTS / script), *args],
                           stdout=fh, stderr=subprocess.STDOUT, timeout=timeout)
    return r.returncode, round((time.perf_counter() - t0) * 1000), of.read_text(errors="ignore").strip()


def sig(frame):
    g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
    return cv2.resize(g, (64, 36), interpolation=cv2.INTER_AREA).astype(np.float32).ravel()


def source_signatures():
    cap = cv2.VideoCapture(str(SOURCE))
    out = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        out.append(sig(f))
    cap.release()
    return np.stack(out)


class Sampler(threading.Thread):
    """1 Hz CPU / RSS / IO sampling of the VisionLayer-owned MediaMTX + publisher + system RAM."""

    def __init__(self):
        super().__init__(daemon=True)
        self.stop = threading.Event()
        self.rows = []
        self.procs = {}

    def _get(self, name):
        pid = owned_pid(name)
        if not pid:
            self.procs.pop(name, None)
            return None
        p = self.procs.get(name)
        if p is None or p.pid != pid:
            try:
                p = psutil.Process(pid)
                p.cpu_percent(None)
                self.procs[name] = p
            except psutil.Error:
                return None
        return p

    def run(self):
        ncpu = psutil.cpu_count(logical=True)
        while not self.stop.wait(1.0):
            row = {"t": time.time(), "sys_ram_pct": psutil.virtual_memory().percent,
                   "sys_avail_mb": psutil.virtual_memory().available // 2**20}
            for name in ("mediamtx", "publisher"):
                p = self._get(name)
                if not p:
                    continue
                try:
                    io = p.io_counters()
                    row[name] = {"cpu_core_pct": p.cpu_percent(None), "rss_mb": p.memory_info().rss / 2**20,
                                 "io_read": io.read_bytes + 0, "io_write": io.write_bytes + 0,
                                 "io_other_read": getattr(io, "other_bytes", 0)}
                except psutil.Error:
                    pass
            row["ncpu"] = ncpu
            self.rows.append(row)


def summarize_proc(rows, name):
    vals = [r[name] for r in rows if name in r]
    if not vals:
        return None
    cpu = [v["cpu_core_pct"] for v in vals]
    rss = [v["rss_mb"] for v in vals]
    return {"samples": len(vals), "cpu_core_pct_avg": round(statistics.mean(cpu), 2), "cpu_core_pct_max": round(max(cpu), 2),
            "rss_mb_avg": round(statistics.mean(rss), 1), "rss_mb_max": round(max(rss), 1)}


def cmd_stream(a):
    sigs = source_signatures()
    n_src = len(sigs)
    print(f"source frames: {n_src}")
    samp = Sampler()
    samp.start()
    # independent client #2: ffmpeg CLI decode to null
    ff_log = RUN / "verify_ffmpeg_client.log"
    ff = subprocess.Popen([str(FFMPEG), "-hide_banner", "-nostdin", "-rtsp_transport", "tcp", "-i", URL,
                           "-t", str(a.seconds), "-an", "-f", "null", "-"],
                          stderr=open(ff_log, "w"), stdout=subprocess.DEVNULL)
    ffps = psutil.Process(ff.pid)
    ffps.cpu_percent(None)
    ff_cpu, ff_rss = [], []

    t_open = time.perf_counter()
    cap = cv2.VideoCapture(URL, cv2.CAP_FFMPEG)
    ok = cap.isOpened()
    first = None
    arr, idxs, dists = [], [], []
    deadline = time.perf_counter() + a.seconds
    prev = None
    last_ff_sample = time.perf_counter()
    while time.perf_counter() < deadline:
        ok, f = cap.read()
        now = time.perf_counter()
        if not ok:
            arr.append((now, None))
            time.sleep(0.05)
            continue
        if first is None:
            first = now - t_open
            h, w = f.shape[:2]
        s = sig(f)
        d = np.abs(sigs - s).mean(axis=1)
        j = int(d.argmin())
        arr.append((now, j))
        dists.append(float(d[j]))
        if now - last_ff_sample >= 1.0:
            last_ff_sample = now
            try:
                ff_cpu.append(ffps.cpu_percent(None))
                ff_rss.append(ffps.memory_info().rss / 2**20)
            except psutil.Error:
                pass
    cap.release()
    samp.stop.set()
    try:
        ff.wait(timeout=20)
    except subprocess.TimeoutExpired:
        ff.kill()

    good = [(t, j) for t, j in arr if j is not None]
    ts = [t for t, _ in good]
    dur = ts[-1] - ts[0]
    gaps = [b - a_ for a_, b in zip(ts, ts[1:])]
    per_sec = {}
    for t in ts:
        per_sec[int(t - ts[0])] = per_sec.get(int(t - ts[0]), 0) + 1
    secs = [v for k, v in sorted(per_sec.items()) if k < int(dur)]  # drop partial last second
    seq = [j for _, j in good]
    exp_ok = sum(1 for p, q in zip(seq, seq[1:]) if q == (p + 1) % n_src)
    wraps = sum(1 for p, q in zip(seq, seq[1:]) if p == n_src - 1 and q == 0)
    anomalies = [(i, p, q) for i, (p, q) in enumerate(zip(seq, seq[1:])) if q != (p + 1) % n_src]
    tail = Path(ff_log).read_text(errors="ignore").replace("\r", "\n").strip().split("\n")
    ff_last = [l for l in tail if l.startswith("frame=")][-1:] or tail[-3:]
    res = {
        "seconds_requested": a.seconds, "client_open_ok": bool(ok or first), "time_to_first_frame_s": round(first, 3) if first else None,
        "resolution": f"{w}x{h}", "frames_received": len(good), "read_failures": len(arr) - len(good),
        "window_s": round(dur, 2), "avg_fps": round((len(good) - 1) / dur, 3),
        "steady_fps_after_10s": round(len([t for t in ts if t > ts[0] + 10]) / max(1e-6, ts[-1] - (ts[0] + 10)), 3),
        "fps_per_second_min": min(secs), "fps_per_second_max": max(secs), "fps_per_second_mean": round(statistics.mean(secs), 3),
        "interframe_gap_ms": {"median": round(statistics.median(gaps) * 1000, 1), "p99": round(sorted(gaps)[int(len(gaps) * .99)] * 1000, 1),
                              "max": round(max(gaps) * 1000, 1), "gaps_over_200ms": sum(1 for g in gaps if g > .2)},
        "source_frames": n_src, "sequence_consecutive": exp_ok, "sequence_total_transitions": len(seq) - 1,
        "loop_wraps_seen": wraps, "sequence_anomalies": len(anomalies), "anomaly_samples": anomalies[:10],
        "match_distance_mean": round(statistics.mean(dists), 3), "match_distance_max": round(max(dists), 3),
        "ffmpeg_client_last_stats": ff_last, "ffmpeg_client_exit": ff.returncode,
        "ffmpeg_client_cpu_core_pct_avg": round(statistics.mean(ff_cpu), 2) if ff_cpu else None,
        "ffmpeg_client_rss_mb_avg": round(statistics.mean(ff_rss), 1) if ff_rss else None,
        "mediamtx": summarize_proc(samp.rows, "mediamtx"), "publisher": summarize_proc(samp.rows, "publisher"),
        "sys_ram_pct_min_max": [min(r["sys_ram_pct"] for r in samp.rows), max(r["sys_ram_pct"] for r in samp.rows)],
        "sys_avail_mb_min": min(r["sys_avail_mb"] for r in samp.rows), "ncpu": psutil.cpu_count(True),
    }
    # I/O throughput (Windows IO counters cover network handles too; compare with packet bitrate)
    for name in ("mediamtx", "publisher"):
        v = [r[name] for r in samp.rows if name in r]
        if len(v) > 2:
            t = (len(v) - 1)
            res[f"{name}_io_MBps_read_write_other"] = [round((v[-1]["io_read"] - v[0]["io_read"]) / t / 1e6, 3),
                                                       round((v[-1]["io_write"] - v[0]["io_write"]) / t / 1e6, 3),
                                                       round((v[-1]["io_other_read"] - v[0]["io_other_read"]) / t / 1e6, 3)]
    Path(a.out).write_text(json.dumps(res, indent=2))
    print(json.dumps(res, indent=2))


class Reader(threading.Thread):
    """Reconnecting RTSP reader; logs state transitions with wall-clock timestamps."""

    def __init__(self):
        super().__init__(daemon=True)
        self.stop = threading.Event()
        self.events = []
        self.frames = 0

    def log(self, ev):
        self.events.append((round(time.perf_counter() - T0, 2), ev))

    def run(self):
        state = "down"
        cap = None
        last_ok = None
        while not self.stop.is_set():
            if cap is None:
                t_o = time.perf_counter()
                cap = cv2.VideoCapture(URL, cv2.CAP_FFMPEG)
                opened = cap.isOpened()
                d_o = time.perf_counter() - t_o
                if d_o > 1.5 or (opened and state != "up"):
                    self.log(f"open {'ok' if opened else 'FAILED'} took {d_o:.2f}s")
                if not opened:
                    cap.release()
                    cap = None
                    time.sleep(0.5)
                    continue
            t_r = time.perf_counter()
            ok, f = cap.read()
            if time.perf_counter() - t_r > 3:
                self.log(f"read blocked {time.perf_counter() - t_r:.1f}s ok={ok}")
            if ok:
                self.frames += 1
                last_ok = time.perf_counter()
                if state != "up":
                    state = "up"
                    self.log("stream_up(first_frame)")
            else:
                if state == "up":
                    self.log(f"stream_lost(read_failed) {round(time.perf_counter() - last_ok, 2)}s after last frame")
                state = "down"
                cap.release()
                cap = None
                time.sleep(0.5)
            if state == "up" and last_ok and time.perf_counter() - last_ok > 3:
                self.log("stall>3s")
                state = "down"
                cap.release()
                cap = None


def probe_ok():
    r = subprocess.run([str(FFPROBE), "-v", "error", "-rtsp_transport", "tcp", "-timeout", "3000000", "-select_streams", "v:0",
                        "-show_entries", "stream=codec_name,width,height", "-of", "csv=p=0", URL], capture_output=True, text=True, timeout=15)
    return r.returncode == 0, (r.stdout.strip() or r.stderr.strip()[:200])


def wait_for(cond, timeout, step=0.2):
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < timeout:
        if cond():
            return round(time.perf_counter() - t0, 2)
        time.sleep(step)
    return None


def cmd_failure(a):
    global T0
    out = {}
    assert probe_ok()[0], "precondition: stream must be up"
    T0 = time.perf_counter()
    rd = Reader()
    rd.start()
    wait_for(lambda: rd.frames > 30, 15)
    out["reader_started_frames"] = rd.frames
    time.sleep(3)

    # --- A. publisher disconnect (hard kill == camera power loss) ---
    t = time.perf_counter()
    out["A_publisher_kill"] = ps1("dev_vcam_publish_stop.ps1")[2]
    out["A_probe_after_kill"] = wait_for(lambda: not probe_ok()[0], 10)
    out["A_probe_msg"] = probe_ok()[1]
    time.sleep(4)
    out["A_reader_events"] = list(rd.events)
    mtx_alive = owned_pid("mediamtx") is not None
    out["A_mediamtx_still_running"] = mtx_alive
    # --- B. publisher restart ---
    rc, ms, msg = ps1("dev_vcam_publish_start.ps1")
    out["B_publisher_restart"] = {"rc": rc, "script_ms": ms, "msg": msg}
    out["B_reader_recovered_after_s"] = wait_for(lambda: rd.events and rd.events[-1][1].startswith("stream_up"), 15)
    time.sleep(3)

    # --- C. MediaMTX restart while publisher running (publisher kept) ---
    pub_pid = owned_pid("publisher")
    t_stop = time.perf_counter()
    rc, ms, msg = ps1("dev_mediamtx_stop.ps1", "-KeepPublisher")
    out["C_mediamtx_stop"] = {"rc": rc, "script_ms": ms, "msg": msg}
    exited = wait_for(lambda: not psutil.pid_exists(pub_pid), 30)
    out["C_publisher_exit_after_s"] = exited
    if exited is None:
        out["C_publisher_note"] = "publisher still alive 30 s after MediaMTX stop"
    log = (RUN / "publisher.log").read_text(errors="ignore").replace("\r", "\n").strip().split("\n")
    out["C_publisher_log_tail"] = [l for l in log if not l.startswith("frame=")][-4:]
    out["C_reader_events_so_far"] = list(rd.events)
    time.sleep(2)
    rc, ms, msg = ps1("dev_mediamtx_start.ps1")
    out["C_mediamtx_restart"] = {"rc": rc, "script_ms": ms, "msg": msg}
    # a stale publisher process (if any) must be cleaned by our stop script before restart
    if owned_pid("publisher") is not None and psutil.pid_exists(owned_pid("publisher")):
        out["C_note_publisher_alive_after_mtx_restart"] = True
    out["C_probe_without_publisher"] = probe_ok()
    rc, ms, msg = ps1("dev_vcam_publish_start.ps1")
    out["C_publisher_restart"] = {"rc": rc, "script_ms": ms, "msg": msg}
    out["C_reader_recovered_after_s"] = wait_for(lambda: rd.events and rd.events[-1][1].startswith("stream_up"), 60)
    time.sleep(5)
    rd.stop.set()
    time.sleep(1)
    out["reader_events_all"] = rd.events
    out["reader_total_frames"] = rd.frames
    out["final_probe"] = probe_ok()
    Path(a.out).write_text(json.dumps(out, indent=2))
    print(json.dumps(out, indent=2))


T0 = time.perf_counter()
if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("stream")
    s.add_argument("--seconds", type=int, default=300)
    s.add_argument("--out", default=str(RUN / "verify_stream.json"))
    f = sp.add_parser("failure")
    f.add_argument("--out", default=str(RUN / "verify_failure.json"))
    a = ap.parse_args()
    faulthandler.dump_traceback_later(1200, exit=True)  # diagnose/abort a hung run
    {"stream": cmd_stream, "failure": cmd_failure}[a.cmd](a)
