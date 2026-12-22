"""Live RTSP camera runtime: one worker per camera, independent of any browser connection.

Pipeline (per worker)::

    LiveRtspSource (isolated ffmpeg decoder, watchdog, bounded buffers)
      -> analysis thread: shared YOLOX session -> tracker -> Unified Detections
      -> DetectionPipeline.handle_batch(...)   (the EXISTING Spatial/Rules/Metrics/Events engine)
      -> snapshot + SQLite Event rows + WebSocket ``event.created``

Threads per live camera (all bounded, all joined on stop): source supervisor, source watchdog,
analysis thread, ordered rules thread. The decoder child process is killed on stop, so nothing can be left behind.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from collections import deque
from queue import Empty, Full, Queue
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from sqlalchemy import update

from app.adapters.models import Camera, Event
from app.api.event_broadcast import broadcast_event_created
from app.api.event_serializers import event_to_payload
from app.domain.live import vision_gateway as vg
from app.domain.live.camera_config import CameraConnection, connection_for, effective_detection_fps
from app.domain.media.paths import event_media_root, relative_media_path, snapshot_file
from app.domain.rules.rule_test import RuleTestSession

logger = logging.getLogger("app.live")

MAX_FRAME_AGE_SEC = float(os.environ.get("VL_LIVE_MAX_FRAME_AGE_SEC", "1.5"))
PREVIEW_MAX_FPS = float(os.environ.get("VL_LIVE_PREVIEW_MAX_FPS", "10"))
PREVIEW_QUALITY = int(os.environ.get("VL_LIVE_PREVIEW_JPEG_QUALITY", "70"))
# Bounded rules backlog. Size 2 stalled analysis whenever SQLite commits spiked
# under UI polling; 8 frames (~0.8 s at 10 FPS) absorbs those bursts without
# unbounded growth. Counting observations are never dropped.
RULES_QUEUE_MAX = max(2, int(os.environ.get("VL_LIVE_RULES_QUEUE_MAX", "8")))

# connection state -> persisted Camera.status (existing UI vocabulary)
_DB_STATUS = {
    "online": "online",
    "connecting": "connecting",
    "reconnecting": "connecting",
    "offline": "offline",
    "error": "source_error",
    "disabled": "offline",
}


def live_snapshot_dir() -> Path:
    d = event_media_root().parent / "camera_snapshots"
    d.mkdir(parents=True, exist_ok=True)
    return d


class _Latency:
    def __init__(self, n: int = 300) -> None:
        self._v: deque[float] = deque(maxlen=n)

    def add(self, ms: float) -> None:
        self._v.append(float(ms))

    def summary(self) -> dict[str, Any]:
        v = sorted(self._v)
        if not v:
            return {"count": 0, "p50": None, "p95": None, "max": None}
        return {
            "count": len(v),
            "p50": round(v[len(v) // 2], 1),
            "p95": round(v[min(len(v) - 1, int(len(v) * 0.95))], 1),
            "max": round(v[-1], 1),
        }


class LiveCameraWorker:
    def __init__(self, manager: "LiveCameraManager", camera: Camera, conn: CameraConnection) -> None:
        self.manager = manager
        self.camera_id = camera.id
        self.camera_name = camera.name
        self.loop = manager.loop
        self.detection_fps = conn.detection_fps
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self.source = vg.create_live_rtsp_source(
            camera.id,
            conn.url,
            detection_fps=conn.detection_fps,
            secrets=conn.secrets,
            on_state_change=self._on_state_change,
            on_interruption=self._on_interruption,
        )
        self.processor = vg.create_live_frame_processor(camera.id, detection_fps=conn.detection_fps)
        self._thread: threading.Thread | None = None
        self._rules_thread: threading.Thread | None = None
        self._rules_q: Queue = Queue(maxsize=RULES_QUEUE_MAX)
        self.rules_queue_max = RULES_QUEUE_MAX
        self.rules_enqueue_wait = _Latency()
        self._rules_busy = False
        self._needs_reset = threading.Event()
        self._seen_epoch = 0
        self.started_at = time.time()

        # analysis stats (analysis thread writes, anyone reads; simple scalars)
        self.analyzed_frames = 0
        self.stale_dropped = 0
        self.events_created = 0
        self.last_event_at: float | None = None
        self.last_analyzed_unix: float | None = None
        self.last_infer_ms = 0.0
        self.last_analysis_frame_age_ms = 0.0
        self.last_detection_count = 0
        self.rules_errors = 0
        self.last_rules_error: str | None = None
        self._det_meter = vg.RateMeter(window_sec=10.0)
        self.pipeline_latency = _Latency()  # frame received -> rules/persistence done
        self.event_latency = _Latency()  # frame received -> event broadcast
        self.infer_latency = _Latency()
        self.track_latency = _Latency()
        self.overlay_latency = _Latency()
        self.rules_latency = _Latency()
        self.preview_latency = _Latency()
        self.preprocess_latency = _Latency()
        self.gpu_infer_latency = _Latency()
        self.postprocess_latency = _Latency()
        self.db_load_latency = _Latency()
        self.spatial_rules_latency = _Latency()
        self.metrics_latency = _Latency()
        self.db_commit_latency = _Latency()
        self.last_track_ms = 0.0
        self.last_overlay_ms = 0.0
        self.last_rules_ms = 0.0
        self.last_preprocess_ms = 0.0
        self.last_gpu_infer_ms = 0.0
        self.last_postprocess_ms = 0.0

        # last analysis result for overlay (boxes belong ONLY to this analyzed frame)
        self._last_boxes: list[dict[str, Any]] = []
        self._last_boxes_wall = 0.0
        self._last_boxes_size = (0, 0)
        self._last_overlay_seq: int | None = None
        self._last_overlay_bgr: np.ndarray | None = None
        self._last_overlay_mono: float = 0.0
        # Developer spatial diagnostics for the same analyzed frame as boxes.
        self._last_spatial_diag: dict[str, Any] = {}

        # preview rate-limit cache
        self._pv_lock = threading.Lock()
        self._pv_cache: dict[bool, tuple[float, int, bytes]] = {}
        self.preview_requests = 0
        self.preview_encodes = 0

    # ----------------------------------------------------------------- lifecycle
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._rules_thread = threading.Thread(
            target=self._rules_loop, name=f"live-rules-{self.camera_id}", daemon=True
        )
        self._rules_thread.start()
        self._thread = threading.Thread(target=self._run, name=f"live-{self.camera_id}", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 8.0) -> bool:
        """Blocking stop (call from a thread / executor). Returns True if fully released."""
        self._stop.set()
        ok = self.source.stop(timeout=timeout)
        t = self._thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout)
        rt = self._rules_thread
        if rt is not None and rt.is_alive() and rt is not threading.current_thread():
            rt.join(timeout)
        return ok and not (t is not None and t.is_alive()) and not (rt is not None and rt.is_alive())

    @property
    def threads_alive(self) -> int:
        n = int(self.source.snapshot().get("threads_alive", 0))
        n += 1 if self._thread is not None and self._thread.is_alive() else 0
        n += 1 if self._rules_thread is not None and self._rules_thread.is_alive() else 0
        return n

    # ----------------------------------------------------------------- source callbacks (source threads)
    def _on_state_change(self, old, new, info) -> None:
        self.manager.schedule_status(self.camera_id, new.value, self)

    def _on_interruption(self, epoch: int) -> None:
        # Transient tracker/spatial state is reset by the analysis thread (single owner).
        self._needs_reset.set()

    # ----------------------------------------------------------------- analysis thread
    def _run(self) -> None:
        try:
            # Warm the shared detector BEFORE frames start queueing (avoids start-up drops).
            try:
                self.processor.warm()
            except Exception:
                logger.exception("live_warmup_failed camera=%s", self.camera_id)
            self.source.start()
            while not self._stop.is_set():
                if self._needs_reset.is_set():
                    self._needs_reset.clear()
                    self._drain_rules()
                    self._reset_transient_state(reason="interruption")
                frame = self.source.get_analysis_frame(0.5)
                if frame is None:
                    continue
                if frame.epoch != self._seen_epoch:
                    # first frame of a (re)connection: make sure no stale tracker/spatial state survives
                    if self._seen_epoch != 0:
                        self._needs_reset.clear()
                        self._drain_rules()
                        self._reset_transient_state(reason="new_connection")
                    self._seen_epoch = frame.epoch
                    self.manager.on_first_frame(self, frame)
                age = time.monotonic() - frame.mono
                self.last_analysis_frame_age_ms = round(age * 1000.0, 1)
                if age > MAX_FRAME_AGE_SEC:
                    self.stale_dropped += 1  # processing fell behind: never analyze very old frames
                    continue
                # live-tunable detection rate
                if abs(self.source.detection_fps - self.detection_fps) > 1e-6:
                    self.detection_fps = self.source.detection_fps
                    self.processor.set_detection_fps(self.detection_fps)
                try:
                    res = self.processor.process(frame)
                except Exception:
                    logger.exception("live_process_failed camera=%s", self.camera_id)
                    self.rules_errors += 1
                    self.last_rules_error = "process_failed"
                    time.sleep(0.2)
                    continue
                self.analyzed_frames += 1
                self._det_meter.mark()
                self.last_analyzed_unix = res.wall_time_unix
                self.last_infer_ms = round(res.infer_ms, 1)
                self.last_track_ms = round(float(getattr(res, "track_ms", 0.0) or 0.0), 1)
                self.last_preprocess_ms = round(float(getattr(res, "preprocess_ms", 0.0) or 0.0), 1)
                self.last_gpu_infer_ms = round(float(getattr(res, "gpu_infer_ms", 0.0) or 0.0), 1)
                self.last_postprocess_ms = round(float(getattr(res, "postprocess_ms", 0.0) or 0.0), 1)
                self.infer_latency.add(self.last_infer_ms)
                self.track_latency.add(self.last_track_ms)
                self.preprocess_latency.add(self.last_preprocess_ms)
                self.gpu_infer_latency.add(self.last_gpu_infer_ms)
                self.postprocess_latency.add(self.last_postprocess_ms)
                self.last_detection_count = len(res.detections)
                # Bind overlay to the exact analyzed frame (never paint onto a newer decode).
                self._last_boxes = res.boxes
                self._last_boxes_wall = time.time()
                self._last_boxes_size = (res.width, res.height)
                self._last_overlay_seq = frame.seq
                self._last_overlay_mono = frame.mono
                t_ov = time.perf_counter()
                try:
                    self._last_overlay_bgr = frame.packet.image_bgr.copy()
                except Exception:
                    self._last_overlay_bgr = None
                self.last_overlay_ms = round((time.perf_counter() - t_ov) * 1000.0, 1)
                self.overlay_latency.add(self.last_overlay_ms)
                with self._pv_lock:
                    self._pv_cache.pop(True, None)  # invalidate overlay cache
                self._enqueue_rules(frame, res)
            self._drain_rules()
        except Exception:
            logger.exception("live_worker_crashed camera=%s", self.camera_id)
        finally:
            self.source.stop()

    def _enqueue_rules(self, frame, res) -> None:
        """Hand detections to the ordered rules thread without dropping counting work."""
        if not res.detections:
            return
        t_wait = time.perf_counter()
        while not self._stop.is_set():
            try:
                self._rules_q.put((frame, res), timeout=0.2)
                self.rules_enqueue_wait.add((time.perf_counter() - t_wait) * 1000.0)
                return
            except Full:
                continue
        self.rules_enqueue_wait.add((time.perf_counter() - t_wait) * 1000.0)

    def _drain_rules(self, timeout: float = 8.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._rules_q.empty() and not self._rules_busy:
                return
            time.sleep(0.01)

    def _rules_loop(self) -> None:
        while True:
            if self._stop.is_set() and self._rules_q.empty():
                return
            try:
                item = self._rules_q.get(timeout=0.2)
            except Empty:
                continue
            frame, res = item
            self._rules_busy = True
            try:
                self._submit_rules(frame, res)
            finally:
                self._rules_busy = False
                self._rules_q.task_done()

    def _submit_rules(self, frame, res) -> None:
        if not res.detections:
            return
        t_rules = time.perf_counter()
        fut = asyncio.run_coroutine_threadsafe(self.manager.handle_detections(self, frame, res), self.loop)
        try:
            n = fut.result(timeout=30)
            self.events_created += int(n or 0)
        except Exception as exc:
            fut.cancel()
            self.rules_errors += 1
            self.last_rules_error = type(exc).__name__
            logger.warning("live_rules_failed camera=%s err=%s", self.camera_id, type(exc).__name__)
        else:
            self.pipeline_latency.add((time.monotonic() - frame.mono) * 1000.0)
            stages = getattr(self.manager.pipeline, "last_batch_stages_ms", None) or {}
            if stages:
                self.db_load_latency.add(float(stages.get("db_load") or 0.0))
                self.spatial_rules_latency.add(float(stages.get("spatial_rules") or 0.0))
                self.metrics_latency.add(float(stages.get("metrics") or 0.0))
                self.db_commit_latency.add(float(stages.get("db_commit") or 0.0))
        self.last_rules_ms = round((time.perf_counter() - t_rules) * 1000.0, 1)
        self.rules_latency.add(self.last_rules_ms)

    def _reset_transient_state(self, *, reason: str) -> None:
        """Connection interruption: drop tracker + spatial state WITHOUT inventing zone exits."""
        self._drain_rules()
        self.processor.reset()
        fut = asyncio.run_coroutine_threadsafe(self.manager.finalize_camera(self.camera_id, reason), self.loop)
        try:
            fut.result(timeout=15)
        except Exception:
            fut.cancel()
            logger.warning("live_reset_failed camera=%s", self.camera_id)
        self._last_boxes = []
        self._last_overlay_seq = None
        self._last_overlay_bgr = None

    # ----------------------------------------------------------------- preview
    def preview_jpeg(self, *, overlay: bool) -> tuple[bytes, int, float] | None:
        """Preview JPEG (rate-limited). Overlay uses the analyzed frame + matching boxes."""
        self.preview_requests += 1
        now = time.monotonic()
        with self._pv_lock:
            cached = self._pv_cache.get(overlay)
            if cached is not None and (now - cached[0]) < 1.0 / PREVIEW_MAX_FPS:
                return cached[2], cached[1], now - cached[0]

            if overlay:
                img = self._last_overlay_bgr
                seq = self._last_overlay_seq
                if img is None or seq is None:
                    # No analysis yet: fall back to latest decode without boxes.
                    frame = self.source.latest_frame()
                    if frame is None:
                        return None
                    img = frame.packet.image_bgr
                    seq = frame.seq
                    age = now - frame.mono
                else:
                    img = img.copy()
                    if self._last_boxes:
                        self._draw_boxes(img)
                    age = now - self._last_overlay_mono if self._last_overlay_mono else 0.0
            else:
                frame = self.source.latest_frame()
                if frame is None:
                    return None
                img = frame.packet.image_bgr
                seq = frame.seq
                age = now - frame.mono

            t_jpg = time.perf_counter()
            ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), PREVIEW_QUALITY])
            self.preview_latency.add((time.perf_counter() - t_jpg) * 1000.0)
            if not ok:
                return None
            data = buf.tobytes()
            self.preview_encodes += 1
            self._pv_cache[overlay] = (now, int(seq), data)
            return data, int(seq), float(age)

    def _draw_boxes(self, img: np.ndarray) -> None:
        """Draw boxes in the analyzed-frame pixel space (no cross-frame scaling)."""
        for b in self._last_boxes:
            x1, y1, x2, y2 = (int(b["bbox"][0]), int(b["bbox"][1]), int(b["bbox"][2]), int(b["bbox"][3]))
            cv2.rectangle(img, (x1, y1), (x2, y2), (60, 220, 90), 2)
            cv2.putText(img, f"{b['class']} #{b['track_id']}", (x1, max(14, y1 - 6)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (60, 220, 90), 1, cv2.LINE_AA)

    # ----------------------------------------------------------------- diagnostics
    def diagnostics(self) -> dict[str, Any]:
        s = self.source.snapshot()
        c = s["counters"]
        proc = self.processor.counters
        dropped_total = int(c["dropped_frames"]) + int(self.stale_dropped)
        return {
            "camera_id": self.camera_id,
            "source_id": s["source_id"],
            "session_id": s["session_id"],
            "connection_state": s["state"],
            "connection_epoch": s["epoch"],
            "stream": s["stream"],
            "received_frames": c["received_frames"],
            "decoded_frames": c["decoded_frames"],
            "truncated_frames": c["truncated_frames"],
            "analyzed_frames": self.analyzed_frames,
            "yolox_inference_count": proc.yolox_inferences,
            "duplicate_inference_count": proc.duplicate_yolox_inferences,
            "skipped_by_rate": c["skipped_by_rate"],
            "selected_for_analysis": c["selected_for_analysis"],
            "dropped_frames": {
                "total": dropped_total,
                "queue_overflow": c["dropped_frames"],
                "stale_before_analysis": self.stale_dropped,
            },
            "received_fps": s["received_fps"],
            "detection_fps_actual": self._det_meter.rate(),
            "detection_fps_target": s["detection_fps_target"],
            "queue_depth": s["queue_depth"],
            "queue_max": s["queue_max"],
            "rules_queue_depth": self._rules_q.qsize(),
            "rules_queue_max": self.rules_queue_max,
            "frame_age_sec": s["frame_age_sec"],
            "analysis_frame_age_ms": self.last_analysis_frame_age_ms,
            "last_frame_unix": s["last_frame_unix"],
            "last_analyzed_unix": self.last_analyzed_unix,
            "online_for_sec": s["online_for_sec"],
            "reconnect_count": c["reconnect_count"],
            "connect_attempts": c["connect_attempts"],
            "consecutive_failures": s["consecutive_failures"],
            "last_error": s["last_error"],
            "execution_provider": _provider_summary(),
            "last_infer_ms": self.last_infer_ms,
            "mean_infer_ms": round(self.processor.mean_infer_ms, 1),
            "last_track_ms": self.last_track_ms,
            "last_overlay_ms": self.last_overlay_ms,
            "last_rules_ms": self.last_rules_ms,
            "last_preprocess_ms": self.last_preprocess_ms,
            "last_gpu_infer_ms": self.last_gpu_infer_ms,
            "last_postprocess_ms": self.last_postprocess_ms,
            "last_batch_stages_ms": dict(getattr(self.manager.pipeline, "last_batch_stages_ms", None) or {}),
            "stage_latency_ms": {
                "preprocess": self.preprocess_latency.summary(),
                "gpu_infer": self.gpu_infer_latency.summary(),
                "postprocess": self.postprocess_latency.summary(),
                "infer": self.infer_latency.summary(),
                "track": self.track_latency.summary(),
                "overlay_copy": self.overlay_latency.summary(),
                "rules_wait": self.rules_latency.summary(),
                "db_load": self.db_load_latency.summary(),
                "spatial_rules": self.spatial_rules_latency.summary(),
                "metrics": self.metrics_latency.summary(),
                "db_commit": self.db_commit_latency.summary(),
                "preview_jpeg": self.preview_latency.summary(),
                "rules_enqueue_wait": self.rules_enqueue_wait.summary(),
            },
            "last_detection_count": self.last_detection_count,
            "events_created": self.events_created,
            "last_event_at": self.last_event_at,
            "pipeline_latency_ms": self.pipeline_latency.summary(),
            "event_latency_ms": self.event_latency.summary(),
            "rules_errors": self.rules_errors,
            "last_rules_error": self.last_rules_error,
            "threads_alive": self.threads_alive,
            "preview": {
                "requests": self.preview_requests,
                "encodes": self.preview_encodes,
                "max_fps": PREVIEW_MAX_FPS,
            },
            "started_at": self.started_at,
        }


def _provider_summary() -> dict[str, Any]:
    info = vg.detector_info()
    return {
        "status": info.get("status"),
        "using_cuda": info.get("using_cuda"),
        "active_providers": info.get("active_providers"),
        "device": info.get("gpu_device_name"),
        "model": info.get("model_name"),
        "fallback_reason": info.get("fallback_reason"),
        "tile": info.get("tile"),
        "last_forward_passes": info.get("last_forward_passes"),
    }


class LiveCameraManager:
    """Owns all live workers; guarantees at most one worker per camera."""

    def __init__(self, session_factory: Any, pipeline: Any, loop: asyncio.AbstractEventLoop) -> None:
        self.session_factory = session_factory
        self.pipeline = pipeline
        self.loop = loop
        self._workers: dict[str, LiveCameraWorker] = {}
        self._fingerprints: dict[str, str] = {}
        self._lock = asyncio.Lock()
        self._status_tasks: set[asyncio.Task] = set()
        self._last_status: dict[str, str] = {}
        # Draft rule tests (Phase 3.3.5C): isolated, in-memory, never persisted.
        self._rule_tests: dict[str, RuleTestSession] = {}

    # ------------------------------------------------------------------ draft rule tests
    def start_rule_test(
        self,
        camera_id: str,
        *,
        conditions: dict[str, Any],
        cooldown_seconds: int = 0,
        max_duration_seconds: int | float | None = None,
    ) -> RuleTestSession:
        """Start (or replace) the draft test for a camera. One active test per camera."""
        self.stop_rule_test(camera_id)
        session = RuleTestSession(
            camera_id=camera_id,
            session_factory=self.session_factory,
            conditions=conditions,
            cooldown_seconds=cooldown_seconds,
            max_duration_seconds=max_duration_seconds,
        )
        self._rule_tests[camera_id] = session
        return session

    def stop_rule_test(
        self, camera_id: str, *, session_id: str | None = None
    ) -> dict[str, Any] | None:
        """Stop + release the camera's test; returns its final status (None if none existed).

        When ``session_id`` is provided, a stale stop from an older browser tab must
        **not** stop a newer session that replaced it.
        """
        session = self._rule_tests.get(camera_id)
        if session is None:
            return None
        if session_id is not None and session.session_id != session_id:
            # Stale stop — leave the active (newer) session running.
            return {
                "active": session.active,
                "session_id": session.session_id,
                "started_at": session.started_at,
                "expires_at": session.expires_at,
                "matches": list(session.matches),
                "match_count": len(session.matches) + session.match_overflow,
                "stale_stop_ignored": True,
            }
        self._rule_tests.pop(camera_id, None)
        final = session.status()
        session.stop()
        final["active"] = False
        return final

    def get_rule_test_status(
        self, camera_id: str, *, session_id: str | None = None
    ) -> dict[str, Any] | None:
        """Status of the camera's test; expired sessions auto-stop but stay readable until stopped."""
        session = self._rule_tests.get(camera_id)
        if session is None:
            return None
        if session_id is not None and session.session_id != session_id:
            return {
                "active": False,
                "session_id": session_id,
                "started_at": None,
                "expires_at": None,
                "matches": [],
                "match_count": 0,
                "stale_session": True,
                "active_session_id": session.session_id,
            }
        return session.status()

    async def _feed_rule_test(self, camera_id: str, detections: list[dict[str, Any]]) -> None:
        session = self._rule_tests.get(camera_id)
        if session is None:
            return
        try:
            await session.evaluate_batch(detections)
        except Exception:  # a draft test must never affect the production path
            logger.exception("rule_test_failed camera=%s", camera_id)

    # ------------------------------------------------------------------ queries
    def get(self, camera_id: str) -> LiveCameraWorker | None:
        return self._workers.get(camera_id)

    def running_ids(self) -> list[str]:
        return list(self._workers)

    def diagnostics(self) -> list[dict[str, Any]]:
        return [w.diagnostics() for w in list(self._workers.values())]

    # ------------------------------------------------------------------ start / stop
    async def start_camera(self, camera: Camera, *, fingerprint: str = "") -> LiveCameraWorker | None:
        conn = connection_for(camera)
        if conn is None:
            return None
        async with self._lock:
            existing = self._workers.get(camera.id)
            if existing is not None:
                if self._fingerprints.get(camera.id) == fingerprint:
                    existing.source.set_detection_fps(conn.detection_fps)
                    return existing  # idempotent: never a duplicate worker
                await self._stop_locked(camera.id)
            worker = LiveCameraWorker(self, camera, conn)
            self._workers[camera.id] = worker
            self._fingerprints[camera.id] = fingerprint
            worker.start()
            try:
                from app.domain.evidence.buffer import buffer_registry, recording_allowed

                if recording_allowed(camera.id):
                    buffer_registry().start(camera.id, conn.url)
            except Exception:
                logger.exception("evidence_buffer_start_failed camera=%s", camera.id)
            logger.info("live_worker_started camera=%s fps=%s", camera.id, conn.detection_fps)
            return worker

    async def stop_camera(self, camera_id: str) -> bool:
        async with self._lock:
            return await self._stop_locked(camera_id)

    async def _stop_locked(self, camera_id: str) -> bool:
        self.stop_rule_test(camera_id)
        worker = self._workers.pop(camera_id, None)
        self._fingerprints.pop(camera_id, None)
        if worker is None:
            return False
        try:
            from app.domain.evidence.buffer import buffer_registry

            buffer_registry().stop(camera_id)
        except Exception:
            logger.exception("evidence_buffer_stop_failed camera=%s", camera_id)
        ok = await asyncio.to_thread(worker.stop, 8.0)
        try:
            await self.finalize_camera(camera_id, "stopped")
        except Exception:
            logger.exception("live_finalize_failed camera=%s", camera_id)
        await self._write_status(camera_id, "disabled")
        logger.info("live_worker_stopped camera=%s clean=%s", camera_id, ok)
        return ok

    async def start_all_enabled(self) -> int:
        from sqlalchemy import select

        started = 0
        async with self.session_factory() as session:
            rows = (await session.execute(select(Camera).where(Camera.enabled.is_(True)))).scalars().all()
            cams = [c for c in rows if c.rtsp_url_encrypted]
            for cam in cams:
                from app.domain.live.camera_config import config_fingerprint

                if await self.start_camera(cam, fingerprint=config_fingerprint(cam)):
                    started += 1
        return started

    async def shutdown(self) -> None:
        for cid in list(self._workers):
            try:
                await self.stop_camera(cid)
            except Exception:
                logger.exception("live_shutdown_failed camera=%s", cid)

    # ------------------------------------------------------------------ callbacks (loop side)
    def schedule_status(self, camera_id: str, state: str, worker: LiveCameraWorker) -> None:
        """Called from source threads; persists the camera status on the event loop."""
        def _create() -> None:
            t = self.loop.create_task(self._write_status(camera_id, state, worker))
            self._status_tasks.add(t)
            t.add_done_callback(self._status_tasks.discard)

        try:
            self.loop.call_soon_threadsafe(_create)
        except RuntimeError:
            pass  # loop closed during shutdown

    async def _write_status(self, camera_id: str, state: str, worker: LiveCameraWorker | None = None) -> None:
        if worker is not None and self._workers.get(camera_id) is not worker:
            return  # stale callback from a replaced/stopped worker
        db_status = _DB_STATUS.get(state, "connecting")
        if self._last_status.get(camera_id) == db_status:
            return
        self._last_status[camera_id] = db_status
        try:
            async with self.session_factory() as session:
                await session.execute(
                    update(Camera).where(Camera.id == camera_id).values(status=db_status)
                )
                await session.commit()
        except Exception:
            logger.exception("live_status_write_failed camera=%s", camera_id)

    def on_first_frame(self, worker: LiveCameraWorker, frame) -> None:
        """Persist a fresh camera snapshot (used by zone/line editors) on every new connection."""
        img = frame.packet.image_bgr
        path = live_snapshot_dir() / f"{worker.camera_id}.jpg"
        try:
            ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
            if ok:
                path.write_bytes(buf.tobytes())
        except Exception:
            return

        async def _set() -> None:
            async with self.session_factory() as session:
                await session.execute(
                    update(Camera).where(Camera.id == worker.camera_id).values(snapshot_path=str(path))
                )
                await session.commit()

        try:
            asyncio.run_coroutine_threadsafe(_set(), self.loop)
        except RuntimeError:
            pass

    # ------------------------------------------------------------------ rules path (loop side)
    async def finalize_camera(self, camera_id: str, reason: str) -> None:
        """Flush open presence into metrics only; never emits product zone_exit alerts."""
        await self.pipeline.finalize_stream(
            camera_id, metrics_scope="production", emit_exit_rules=False
        )
        logger.info("live_state_reset camera=%s reason=%s", camera_id, reason)

    async def handle_detections(self, worker: LiveCameraWorker, frame, res) -> int:
        ids = await self.pipeline.handle_batch(
            res.detections,
            once_per_track=False,
            metrics_scope="production",
            allow_stale_expiry=True,
            emit_exit_rules=False,
        )
        # Draft rule test: same detections, no extra inference, fully isolated state.
        await self._feed_rule_test(worker.camera_id, res.detections)
        try:
            worker._last_spatial_diag = self._build_spatial_diag(worker, frame, res)
        except Exception:
            logger.exception("spatial_diag_build_failed camera=%s", worker.camera_id)
        if not ids:
            return 0
        img = frame.packet.image_bgr
        async with self.session_factory() as session:
            rows: list[Event] = []
            for eid in ids:
                row = await session.get(Event, eid)
                if row is None:
                    continue
                rows.append(row)
            for row in rows:
                payload = dict(row.payload_json or {})
                payload["live"] = True
                det = payload.get("detection") or {}
                try:
                    from app.domain.evidence.buffer import buffer_registry
                    from app.domain.evidence.service import evidence_context

                    recording = buffer_registry().get(row.camera_id) is not None
                    if not recording:
                        payload["clip_unavailable_reason"] = "live_source_no_recorder"
                    context = evidence_context(row)
                    context["bbox"] = det.get("bbox") or context.get("bbox")
                    ok = await asyncio.to_thread(_write_event_snapshot, row.id, img, context)
                except Exception:
                    ok = False
                    payload["clip_unavailable_reason"] = payload.get("clip_unavailable_reason") or "live_source_no_recorder"
                payload["frame_index"] = det.get("frame_index")
                row.payload_json = payload
                if ok:
                    row.snapshot_path = relative_media_path(row.id, "snapshot.jpg")
                    row.media_status = "snapshot_only"
                else:
                    row.media_status = "unavailable"
            await session.commit()
            for row in rows:
                await broadcast_event_created(event_to_payload(row))
                worker.last_event_at = time.time()
                worker.event_latency.add((time.monotonic() - frame.mono) * 1000.0)
                try:
                    from app.domain.evidence.service import get_evidence_service

                    service = get_evidence_service()
                    if service is not None:
                        await service.request_for_event(row.id)
                except Exception:
                    logger.exception("evidence_request_failed event=%s", row.id)
        return len(rows)

    def _build_spatial_diag(self, worker: LiveCameraWorker, frame, res) -> dict[str, Any]:
        """Developer-only spatial overlay payload aligned to the analyzed frame."""
        from app.domain.spatial.reference_point import build_reference

        w = int(getattr(res, "width", 0) or 0)
        h = int(getattr(res, "height", 0) or 0)
        tracks: list[dict[str, Any]] = []
        for b in getattr(res, "boxes", None) or worker._last_boxes or []:
            bbox = b.get("bbox")
            cls = str(b.get("class") or "")
            entry: dict[str, Any] = {
                "track_id": b.get("track_id"),
                "class": cls,
                "raw_class": b.get("raw_class") or cls,
                "object_family": b.get("object_family"),
                "confidence": b.get("confidence"),
                "bbox": bbox,
            }
            if bbox and len(bbox) == 4 and w > 0 and h > 0:
                tid = int(b.get("track_id") or -1)
                prev = self.pipeline._ref_prev.get((worker.camera_id, tid))
                ref = build_reference(bbox, (w, h), object_class=cls, previous_stabilized=prev)
                traj = self.pipeline.trajectories.get(worker.camera_id, tid)
                entry["raw_point"] = ref.raw
                entry["stabilized_point"] = ref.stabilized
                entry["trajectory"] = list(traj.recent_points(10)) if traj else [ref.stabilized]
            tracks.append(entry)

        pipe_diag = getattr(self.pipeline, "last_diagnostics", {}) or {}
        crossings = [
            {
                "line_id": getattr(ev, "line_id", None),
                "track_id": getattr(ev, "track_id", None),
                "direction": getattr(ev, "direction", None),
                "intersection": getattr(ev, "intersection_point", None),
                "point": getattr(ev, "point", None),
            }
            for ev in getattr(self.pipeline, "_last_batch_spatial", []) or []
            if getattr(ev, "kind", None) == "line_cross"
        ]
        # Prefer intersections from recent diagnostics payload if present
        return {
            "frame_seq": int(getattr(frame.packet, "frame_index", 0) or 0),
            "frame_size": [w, h],
            "wall_time_unix": getattr(res, "wall_time_unix", None),
            "tracks": tracks,
            "rejections": list(pipe_diag.get("rejections") or [])[-20:],
            "confirmed_crossings": crossings[-20:],
            "reliability_trace_enabled": bool(pipe_diag.get("reliability_trace_enabled")),
            "reliability_trace": list(pipe_diag.get("reliability_trace") or [])[-40:],
        }


def _write_event_snapshot(event_id: str, img: np.ndarray, context: dict | None) -> bool:
    from app.domain.evidence.overlay import render_evidence_snapshot
    from app.domain.media.paths import original_snapshot_file

    path = snapshot_file(event_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    original_ok, original_buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
    if original_ok:
        original_snapshot_file(event_id).write_bytes(original_buf.tobytes())
    drawn = render_evidence_snapshot(img, context or {})
    ok, buf = cv2.imencode(".jpg", drawn, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
    if not ok:
        return False
    path.write_bytes(buf.tobytes())
    return True
