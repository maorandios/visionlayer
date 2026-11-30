#!/usr/bin/env python3
"""Controlled CPU vs CUDA benchmark for YOLOX on a local MP4 (Phase 1).

Uses edge-api / vision PYTHONPATH. Does not tune accuracy settings.

Example:
  services/edge-api/.venv/Scripts/python.exe scripts/benchmark-onnx-providers.py ^
    --video data/test-videos/vlab_45be5df903ba.mp4 --mode cuda --out docs/phases/gpu-bench-cuda.json
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
VISION = REPO / "services" / "vision"
if str(VISION) not in sys.path:
    sys.path.insert(0, str(VISION))


def _gpu_stats() -> dict:
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=5,
        ).strip()
        parts = [p.strip() for p in out.split(",")]
        return {
            "gpu_name": parts[0] if parts else None,
            "gpu_util_pct": float(parts[1]) if len(parts) > 1 else None,
            "vram_used_mib": float(parts[2]) if len(parts) > 2 else None,
            "vram_total_mib": float(parts[3]) if len(parts) > 3 else None,
        }
    except Exception as exc:
        return {"error": str(exc)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", type=Path, required=True)
    ap.add_argument("--mode", choices=["cpu", "cuda", "auto"], default="auto")
    ap.add_argument("--model", type=Path, default=REPO / "data" / "models" / "yolox_s.onnx")
    ap.add_argument("--stride", type=int, default=3)
    ap.add_argument("--warmup", type=int, default=1)
    ap.add_argument("--camera-id", default="bench_cam")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    os.environ["VISION_EXECUTION_PROVIDER"] = args.mode
    from runtime_config import clear_vision_runtime_config_cache

    clear_vision_runtime_config_cache()

    from detectors.yolox_onnx import YoloxOnnxDetector
    from pipeline.video_analyzer import analyze_video
    from sources.uploaded_video import UploadedVideoSource
    from trackers.bytetrack_adapter import ByteTrackAdapter

    if not args.video.is_file():
        print(json.dumps({"error": f"video missing: {args.video}"}))
        return 2
    if not args.model.is_file():
        print(json.dumps({"error": f"model missing: {args.model}"}))
        return 2

    gpu_before = _gpu_stats()
    t_init0 = time.perf_counter()
    detector = YoloxOnnxDetector(args.model, execution_provider=args.mode)
    init_sec = time.perf_counter() - t_init0
    provider_info = detector.provider_info

    def _run_once() -> tuple:
        src = UploadedVideoSource(camera_id=args.camera_id, path=args.video)
        meta = src.metadata()
        fps = float(meta.fps) if meta.fps and meta.fps > 0 else 25.0
        tracker = ByteTrackAdapter(frame_rate=max(1.0, fps / max(1, args.stride)))
        t0 = time.perf_counter()
        result = analyze_video(
            src,
            detector,
            tracker=tracker,
            camera_id=args.camera_id,
            base_unix_ts=1_700_000_000.0,
            source_label="development_video",
            frame_stride=args.stride,
        )
        return result, time.perf_counter() - t0, meta

    for _ in range(max(0, args.warmup)):
        _run_once()

    result, e2e_sec, meta = _run_once()
    gpu_after = _gpu_stats()
    m = result.metrics
    report = {
        "mode_requested": args.mode,
        "provider_info": provider_info,
        "model": str(args.model),
        "video": str(args.video),
        "video_meta": {
            "width": meta.width,
            "height": meta.height,
            "fps": meta.fps,
            "duration_sec": meta.duration_sec,
            "frame_count": meta.frame_count,
        },
        "frame_stride": args.stride,
        "model_init_sec": round(init_sec, 4),
        "frames_read": m.frames_read,
        "frames_analyzed_by_detector": m.frames_analyzed_by_detector,
        "detector_inference_ms_total": round(m.detector_inference_ms_total, 2),
        "detector_inference_ms_avg": round(m.detector_inference_ms_avg, 3),
        "inference_fps": (
            round(1000.0 / m.detector_inference_ms_avg, 2) if m.detector_inference_ms_avg > 0 else None
        ),
        "e2e_sec": round(e2e_sec, 4),
        "e2e_fps_analyzed": (
            round(m.frames_analyzed_by_detector / e2e_sec, 2) if e2e_sec > 0 else None
        ),
        "detections_count": m.detections_count,
        "unique_tracks": m.unique_tracks,
        "class_counts": m.class_counts,
        "gpu_before": gpu_before,
        "gpu_after": gpu_after,
        "using_cuda": bool(provider_info.get("using_cuda")),
    }
    text = json.dumps(report, indent=2)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
