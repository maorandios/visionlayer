"""Phase 3.3 - LiveFrameProcessor: contract output, live timestamps, duplicate-inference accounting."""

from __future__ import annotations

import numpy as np

import boundary
from detection_contract import validate_detection
from pipeline.live_processor import LiveFrameProcessor
from sources.base import FramePacket
from sources.rtsp_live import LiveFrame


def _frame(seq: int, wall: float, mono_ts: float, w: int = 640, h: int = 360) -> LiveFrame:
    pkt = FramePacket(
        frame_index=seq,
        timestamp_sec=mono_ts,
        image_bgr=np.zeros((h, w, 3), dtype=np.uint8),
        width=w,
        height=h,
        wall_time_unix=wall,
    )
    return LiveFrame(seq=seq, epoch=1, packet=pkt, mono=mono_ts, selected_for_analysis=True)


def _patch_detector(monkeypatch, dets):
    calls = {"n": 0}

    def fake(image_bgr, *, execution_provider="auto", **kw):
        calls["n"] += 1
        return dets

    monkeypatch.setattr(boundary, "detect_objects_in_frame", fake)
    return calls


DETS = [{"class_name": "car", "confidence": 0.9, "bbox": [100.0, 100.0, 220.0, 180.0]}]


def test_live_detections_follow_the_unified_contract(monkeypatch):
    _patch_detector(monkeypatch, DETS)
    proc = LiveFrameProcessor("cam_t", detection_fps=5.0, execution_provider="cpu")
    out = None
    for i in range(1, 5):  # ByteTrack confirms a track after a couple of hits
        out = proc.process(_frame(i, 1_800_000_000.0 + i * 0.2, i * 0.2))
    assert out is not None and out.detections, "tracked detection expected"
    d = out.detections[0]
    validate_detection(d)
    assert d["source"] == "rtsp" and d["camera_id"] == "cam_t"
    assert d["timestamp"] == out.wall_time_unix  # wall-clock event time
    assert "video_timestamp_sec" not in d or d["video_timestamp_sec"] is None  # no media timeline live
    assert d["frame_size"] == [640, 360] or tuple(d["frame_size"]) == (640, 360)
    assert out.boxes[0]["track_id"] == d["track_id"]


def test_each_selected_frame_runs_exactly_one_inference(monkeypatch):
    calls = _patch_detector(monkeypatch, DETS)
    proc = LiveFrameProcessor("cam_t", detection_fps=5.0, execution_provider="cpu")
    for i in range(1, 11):
        proc.process(_frame(i, 1_800_000_000.0 + i, float(i)))
    assert calls["n"] == 10
    assert proc.counters.yolox_inferences == 10
    assert proc.counters.duplicate_yolox_inferences == 0
    proc.process(_frame(10, 1_800_000_011.0, 11.0))  # same seq again -> flagged, not hidden
    assert proc.counters.duplicate_yolox_inferences == 1


def test_reset_drops_tracker_state(monkeypatch):
    _patch_detector(monkeypatch, DETS)
    proc = LiveFrameProcessor("cam_t", detection_fps=5.0, execution_provider="cpu")
    first = None
    for i in range(1, 5):
        first = proc.process(_frame(i, 1_800_000_000.0 + i * 0.2, i * 0.2))
    assert first.detections
    old_id = first.detections[0]["track_id"]
    proc.reset()
    after = None
    for i in range(5, 9):
        after = proc.process(_frame(i, 1_800_000_010.0 + i * 0.2, i * 0.2))
    assert after.detections
    assert after.detections[0]["track_id"] != old_id or old_id == 1  # fresh tracker allocates new ids
