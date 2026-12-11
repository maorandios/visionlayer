"""Real-time Video Lab simulation — incremental detect → rules → WebSocket.

Paces MP4 analysis at source speed (1x) by default. Detections are flushed to
the product DetectionPipeline in small batches so alerts appear before EOF.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Awaitable

from app.domain.video_lab.service import parse_test_start_unix

logger = logging.getLogger(__name__)

PublishChunkFn = Callable[[list[dict[str, Any]], str, bool], Awaitable[list[str]]]
# (detections, analysis_run_id, finalize) -> event ids
ClearTrackerFn = Callable[[str], None]
FinalizeFn = Callable[[str, str], Awaitable[list[str]]]
# (camera_id, analysis_run_id) -> event ids


class SimState(str, Enum):
    idle = "idle"
    running = "running"
    paused = "paused"
    completed = "completed"
    stopped = "stopped"
    failed = "failed"


@dataclass
class SimulationSession:
    id: str
    asset_id: str
    camera_id: str
    job_id: str
    mode: str = "realtime"  # realtime | accelerated
    execution_provider: str = "auto"
    frame_stride: int = 1
    state: SimState = SimState.idle
    error_he: str | None = None
    base_unix_ts: float = 0.0
    video_duration_sec: float = 0.0
    source_fps: float = 0.0
    current_video_sec: float = 0.0
    frames_analyzed: int = 0
    detections_count: int = 0
    events_count: int = 0
    active_tracks: int = 0
    infer_fps: float = 0.0
    latency_ms: float = 0.0
    queue_depth: int = 0
    behind_realtime: bool = False
    effective_provider: str | None = None
    event_ids: list[str] = field(default_factory=list)
    # Bounded live overlays for UI sync (keep last N frames)
    overlays: deque = field(default_factory=lambda: deque(maxlen=120))
    inspector_tail: deque = field(default_factory=lambda: deque(maxlen=80))
    started_at: float | None = None
    finished_at: float | None = None
    # Phase 2.4 combined processing
    enable_semantic_shared: bool = False
    semantic_index_policy: str = "efficient"
    semantic_sample_interval_sec: float = 1.0
    pipeline_counters: dict[str, Any] = field(default_factory=dict)
    semantic_stored_scenes: int = 0
    semantic_stored_objects: int = 0
    semantic_coverage_gaps: int = 0


# Process-wide registry (dev single-hub).
_sessions: dict[str, SimulationSession] = {}
_lock = threading.Lock()
_control: dict[str, dict[str, Any]] = {}  # pause_event, stop_flag, task


def get_session(session_id: str) -> SimulationSession | None:
    with _lock:
        return _sessions.get(session_id)


def list_sessions() -> list[SimulationSession]:
    with _lock:
        return list(_sessions.values())


def session_to_dict(s: SimulationSession) -> dict[str, Any]:
    return {
        "id": s.id,
        "asset_id": s.asset_id,
        "camera_id": s.camera_id,
        "job_id": s.job_id,
        "mode": s.mode,
        "execution_provider": s.execution_provider,
        "frame_stride": s.frame_stride,
        "state": s.state.value,
        "error_he": s.error_he,
        "base_unix_ts": s.base_unix_ts,
        "video_duration_sec": round(s.video_duration_sec, 3),
        "source_fps": round(s.source_fps, 3),
        "current_video_sec": round(s.current_video_sec, 3),
        "frames_analyzed": s.frames_analyzed,
        "detections_count": s.detections_count,
        "events_count": s.events_count,
        "active_tracks": s.active_tracks,
        "infer_fps": round(s.infer_fps, 2),
        "latency_ms": round(s.latency_ms, 1),
        "queue_depth": s.queue_depth,
        "behind_realtime": s.behind_realtime,
        "effective_provider": s.effective_provider,
        "event_ids": list(s.event_ids),
        "overlays": list(s.overlays),
        "inspector_tail": list(s.inspector_tail),
        "started_at": s.started_at,
        "finished_at": s.finished_at,
        "enable_semantic_shared": s.enable_semantic_shared,
        "semantic_index_policy": s.semantic_index_policy,
        "semantic_stored_scenes": s.semantic_stored_scenes,
        "semantic_stored_objects": s.semantic_stored_objects,
        "semantic_coverage_gaps": s.semantic_coverage_gaps,
        "pipeline_counters": dict(s.pipeline_counters),
        "simulation_note_he": (
            "נתוני סימולציה מתויגים — אינם היסטוריית מצלמה תפעולית."
            if s.enable_semantic_shared
            else None
        ),
    }


def pause_session(session_id: str) -> SimulationSession | None:
    ctl = _control.get(session_id)
    sess = get_session(session_id)
    if not ctl or not sess or sess.state != SimState.running:
        return sess
    ctl["pause_event"].clear()
    sess.state = SimState.paused
    return sess


def resume_session(session_id: str) -> SimulationSession | None:
    ctl = _control.get(session_id)
    sess = get_session(session_id)
    if not ctl or not sess or sess.state != SimState.paused:
        return sess
    ctl["reanchor_pace"] = True
    ctl["pause_event"].set()
    sess.state = SimState.running
    sess.behind_realtime = False
    return sess


async def stop_session(
    session_id: str,
    *,
    finalize_fn: FinalizeFn | None = None,
) -> SimulationSession | None:
    ctl = _control.get(session_id)
    sess = get_session(session_id)
    if not sess:
        return None
    if ctl:
        ctl["stop"] = True
        ctl["pause_event"].set()  # unblock if paused
    if finalize_fn and sess.state in {SimState.running, SimState.paused}:
        try:
            ids = await finalize_fn(sess.camera_id, sess.id)
            sess.event_ids.extend(ids)
            sess.events_count = len(sess.event_ids)
        except Exception:
            logger.exception("simulation_finalize_failed id=%s", session_id)
    sess.state = SimState.stopped
    sess.finished_at = time.time()
    return sess


def job_id_has_live_simulation(job_id: str) -> bool:
    """True if any in-memory session still holds this Video Lab job as running/paused."""
    with _lock:
        for s in _sessions.values():
            if s.job_id == job_id and s.state in {SimState.running, SimState.paused}:
                return True
    return False


async def start_simulation(
    *,
    asset: Any,
    job_id: str,
    publish_chunk: PublishChunkFn,
    clear_tracker: ClearTrackerFn,
    finalize_fn: FinalizeFn,
    on_complete: Callable[[SimulationSession], Awaitable[None]] | None = None,
    mode: str = "realtime",
    execution_provider: str = "auto",
    frame_stride: int = 1,
    test_start_datetime: str | None = None,
    prefer_onnx: bool = True,
    enable_semantic_shared: bool = False,
    semantic_index_policy: str = "efficient",
    semantic_sample_interval_sec: float = 1.0,
) -> SimulationSession:
    """Start a background paced simulation for an uploaded Video Lab asset."""
    session_id = f"vsim_{uuid.uuid4().hex[:12]}"
    base = parse_test_start_unix(test_start_datetime) or time.time()
    sess = SimulationSession(
        id=session_id,
        asset_id=asset.id,
        camera_id=asset.camera_id,
        job_id=job_id,
        mode=mode if mode in {"realtime", "accelerated"} else "realtime",
        execution_provider=execution_provider,
        frame_stride=max(1, int(frame_stride)),
        state=SimState.running,
        base_unix_ts=float(base),
        video_duration_sec=float(asset.duration_sec or 0),
        source_fps=float(asset.fps or 0),
        started_at=time.time(),
        enable_semantic_shared=bool(enable_semantic_shared),
        semantic_index_policy=str(semantic_index_policy or "efficient"),
        semantic_sample_interval_sec=float(semantic_sample_interval_sec or 1.0),
    )
    pause_event = asyncio.Event()
    pause_event.set()
    ctl: dict[str, Any] = {"pause_event": pause_event, "stop": False}
    with _lock:
        _sessions[session_id] = sess
        _control[session_id] = ctl

    clear_tracker(asset.camera_id)

    async def _runner() -> None:
        try:
            await _run_loop(
                sess=sess,
                ctl=ctl,
                video_path=str(asset.stored_path),
                publish_chunk=publish_chunk,
                finalize_fn=finalize_fn,
                prefer_onnx=prefer_onnx,
            )
        except Exception:
            logger.exception("simulation_failed id=%s", session_id)
            sess.state = SimState.failed
            sess.error_he = "הסימולציה נכשלה. בדקו את קובץ הווידאו או ספק ה־GPU."
            sess.finished_at = time.time()
            try:
                await finalize_fn(sess.camera_id, sess.id)
            except Exception:
                pass
        finally:
            # Always release single-analysis lock + persist job status.
            if on_complete is not None:
                try:
                    await on_complete(sess)
                except Exception:
                    logger.exception("simulation_on_complete_failed id=%s job=%s", session_id, job_id)

    task = asyncio.create_task(_runner())
    ctl["task"] = task
    return sess


async def _run_loop(
    *,
    sess: SimulationSession,
    ctl: dict[str, Any],
    video_path: str,
    publish_chunk: PublishChunkFn,
    finalize_fn: FinalizeFn,
    prefer_onnx: bool,
) -> None:
    from app.domain.video_lab.service import _ensure_vision_path, _repo_paths

    _ensure_vision_path()
    from boundary import analyze_uploaded_video, get_vision_runtime_config, resolve_model_order
    from runtime_config import get_vision_runtime_config as _rt  # noqa: F401 — ensure importable

    import os

    # Pin execution provider for this process for the duration of the run.
    prev_ep = os.environ.get("VISION_EXECUTION_PROVIDER")
    os.environ["VISION_EXECUTION_PROVIDER"] = sess.execution_provider

    _, _, _, models, _ = _repo_paths()
    model_path = None
    for name in resolve_model_order():
        candidate = models / name
        if candidate.is_file():
            model_path = candidate
            break

    runtime = get_vision_runtime_config()
    sess.effective_provider = str(
        getattr(runtime, "execution_provider", None) or sess.execution_provider
    )

    loop = asyncio.get_running_loop()
    det_queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue(maxsize=512)
    # Import shared counters from vision when available
    shared_counters = None
    sem_consumer = None
    try:
        from pipeline.shared_frame import SharedPipelineCounters

        shared_counters = SharedPipelineCounters()
    except Exception:
        shared_counters = None
    if sess.enable_semantic_shared:
        from app.domain.semantic.shared_consumer import SharedSemanticConsumer

        sem_consumer = SharedSemanticConsumer(
            asset_id=sess.asset_id,
            camera_id=sess.camera_id,
            session_id=sess.id,
            index_policy=sess.semantic_index_policy,
            sample_interval_sec=sess.semantic_sample_interval_sec,
            execution_provider=sess.execution_provider,
            counters=shared_counters,
        )
        sem_consumer.start()
    pace_realtime = sess.mode == "realtime"
    # Anchor wall clock on the *first detection*, not analyze() start — model
    # warmup would otherwise mark every run as "behind realtime" and the UI
    # would seek the playing video backwards (jumps).
    pace: dict[str, Any] = {"wall0": None, "last_t": -1.0}
    infer_samples: deque[float] = deque(maxlen=30)
    last_infer_mark = {"t": time.perf_counter(), "n": 0}

    def _on_detection(det: dict[str, Any]) -> None:
        # Called from worker thread — schedule onto asyncio loop.
        fut = asyncio.run_coroutine_threadsafe(det_queue.put(det), loop)
        try:
            fut.result(timeout=2.0)
        except Exception:
            pass

    def _on_progress(done: int, total: int, phase_he: str) -> None:
        sess.frames_analyzed = int(done)
        # Wait while paused / check stop from worker via ctl flag
        while not ctl["pause_event"].is_set() and not ctl["stop"]:
            time.sleep(0.05)
        if ctl["stop"]:
            raise InterruptedError("simulation_stopped")
        # Live infer FPS from frame progress (shown during the run, not only at EOF).
        now = time.perf_counter()
        dt = now - last_infer_mark["t"]
        if dt >= 0.5:
            dn = int(done) - int(last_infer_mark["n"])
            if dn > 0 and dt > 0:
                sess.infer_fps = dn / dt
            last_infer_mark["t"] = now
            last_infer_mark["n"] = int(done)

    def _on_detection_paced(det: dict[str, Any]) -> None:
        video_t = float(det.get("video_timestamp_sec") or 0.0)
        sess.current_video_sec = video_t
        if pace_realtime:
            if ctl.pop("reanchor_pace", False) or pace["wall0"] is None:
                pace["wall0"] = time.perf_counter() - video_t
                sess.behind_realtime = False
            # Pace once per source timestamp (frame), not per detection box.
            if video_t > float(pace["last_t"]) + 1e-4:
                target = float(pace["wall0"]) + video_t
                now = time.perf_counter()
                delay = target - now
                if delay > 0.002:
                    end = time.perf_counter() + delay
                    while time.perf_counter() < end:
                        if ctl["stop"]:
                            raise InterruptedError("simulation_stopped")
                        while not ctl["pause_event"].is_set() and not ctl["stop"]:
                            time.sleep(0.05)
                            end += 0.05  # don't burn pause time as lag
                            # Keep realtime anchor honest across long pauses.
                            pace["wall0"] = time.perf_counter() - video_t
                            end = time.perf_counter() + 0.002
                        time.sleep(min(0.05, max(0.0, end - time.perf_counter())))
                    sess.behind_realtime = False
                elif delay < -0.75:
                    sess.behind_realtime = True
                elif delay > -0.2:
                    sess.behind_realtime = False
                pace["last_t"] = video_t
        t_box = {
            "frame_index": det.get("frame_index"),
            "timestamp_sec": video_t,
            "boxes": [
                {
                    "track_id": det.get("track_id"),
                    "class": det.get("class"),
                    "confidence": det.get("confidence"),
                    "bbox": det.get("bbox"),
                }
            ],
        }
        # Merge overlays for same frame in session buffer
        _append_overlay(sess, t_box)
        _on_detection(det)

    async def _consumer() -> None:
        buf: list[dict[str, Any]] = []
        flush_every = 8  # small batches for progressive rules/WS
        while True:
            item = await det_queue.get()
            if item is None:
                if buf:
                    ids = await publish_chunk(buf, sess.id, False)
                    sess.event_ids.extend(ids)
                    sess.events_count = len(sess.event_ids)
                break
            buf.append(item)
            sess.detections_count += 1
            sess.queue_depth = det_queue.qsize()
            tid = item.get("track_id")
            if tid is not None:
                # approximate active tracks from recent overlay
                pass
            if len(buf) >= flush_every:
                t0 = time.perf_counter()
                ids = await publish_chunk(buf, sess.id, False)
                sess.latency_ms = (time.perf_counter() - t0) * 1000.0
                sess.event_ids.extend(ids)
                sess.events_count = len(sess.event_ids)
                buf = []

    consumer_task = asyncio.create_task(_consumer())

    def _on_frame_analysis(
        frame_index: int,
        timestamp_sec: float,
        width: int,
        height: int,
        image_bgr: Any,
        frame_dets: list[dict[str, Any]],
    ) -> None:
        if sem_consumer is None:
            return
        # Rules already received detections via on_detection; semantic reuses
        # the same YOLOX outputs (no second detector call for this frame).
        sem_consumer.submit_frame(
            frame_index=frame_index,
            timestamp_sec=timestamp_sec,
            width=width,
            height=height,
            image_bgr=image_bgr,
            detections=frame_dets,
        )

    def _analyze() -> Any:
        return analyze_uploaded_video(
            video_path=video_path,
            camera_id=sess.camera_id,
            prefer_onnx=prefer_onnx and model_path is not None,
            model_path=model_path,
            on_detection=_on_detection_paced,
            on_progress=_on_progress,
            on_frame_analysis=_on_frame_analysis if sem_consumer else None,
            shared_counters=shared_counters,
            base_unix_ts=sess.base_unix_ts,
            frame_stride=sess.frame_stride,
        )

    try:
        result = await asyncio.to_thread(_analyze)
        sess.video_duration_sec = float(result.metrics.video_duration_sec or sess.video_duration_sec)
        sess.source_fps = float(
            (result.metrics.runtime_config or {}).get("source_fps") or sess.source_fps
        )
        if result.metrics.detector_inference_ms_avg:
            sess.infer_fps = 1000.0 / max(0.001, float(result.metrics.detector_inference_ms_avg))
        # Capture provider from result if present
        rc = result.metrics.runtime_config or {}
        if rc.get("execution_provider"):
            sess.effective_provider = str(rc["execution_provider"])
        # Drain remaining overlays from result for UI
        for o in result.overlays[-40:]:
            _append_overlay(
                sess,
                {
                    "frame_index": o.frame_index,
                    "timestamp_sec": o.timestamp_sec,
                    "boxes": o.boxes,
                },
            )
    except InterruptedError:
        pass
    finally:
        await det_queue.put(None)
        await consumer_task
        if sem_consumer is not None:
            await asyncio.to_thread(sem_consumer.stop, timeout=60.0)
            sess.semantic_stored_scenes = sem_consumer.stored_scenes
            sess.semantic_stored_objects = sem_consumer.stored_objects
            sess.semantic_coverage_gaps = sem_consumer.coverage_gaps
        if shared_counters is not None:
            sess.pipeline_counters = shared_counters.to_dict()
            # Combined mode: one YOLOX per analyzed frame — duplicates must stay 0.
            shared_counters.rules_batches = sess.events_count
        # End-of-stream: metrics finalize, no false physical exit alerts
        ids = await finalize_fn(sess.camera_id, sess.id)
        sess.event_ids.extend(ids)
        sess.events_count = len(sess.event_ids)
        if prev_ep is None:
            os.environ.pop("VISION_EXECUTION_PROVIDER", None)
        else:
            os.environ["VISION_EXECUTION_PROVIDER"] = prev_ep

    if ctl["stop"]:
        sess.state = SimState.stopped
    elif sess.state != SimState.failed:
        sess.state = SimState.completed
    sess.finished_at = time.time()
    sess.current_video_sec = sess.video_duration_sec


def _append_overlay(sess: SimulationSession, frame: dict[str, Any]) -> None:
    """Merge boxes for the same timestamp into the bounded overlay buffer."""
    ts = float(frame.get("timestamp_sec") or 0.0)
    if sess.overlays and abs(float(sess.overlays[-1].get("timestamp_sec", -1)) - ts) < 1e-3:
        existing = sess.overlays[-1]
        boxes = list(existing.get("boxes") or [])
        boxes.extend(frame.get("boxes") or [])
        existing["boxes"] = boxes
    else:
        sess.overlays.append(frame)
