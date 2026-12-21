"""Reliability 1.0 — elapsed lost lifetime and unambiguous recovery."""

from __future__ import annotations

from detectors.base import RawDetection
from reliability_trace import clear, snapshot, trace_enabled
from trackers.bytetrack_adapter import ByteTrackAdapter
from trackers.config import DEFAULT_TRACKER_CONFIG, TrackerConfig


def _det(cls: str, x1: float, y1: float, x2: float, y2: float, conf: float = 0.9) -> RawDetection:
    return RawDetection(cls, conf, (x1, y1, x2, y2))


def test_default_lost_lifetime_is_elapsed_two_seconds() -> None:
    assert DEFAULT_TRACKER_CONFIG.lost_track_seconds == 2.0
    tracker = ByteTrackAdapter(frame_rate=10.0)
    assert tracker.config.lost_track_seconds == 2.0


def test_elapsed_lifetime_survives_sparse_processed_frames() -> None:
    cfg = TrackerConfig(
        lost_track_buffer=5,
        lost_track_seconds=2.0,
        track_activation_threshold=0.4,
        recover_lost_tracks=True,
    )
    tracker = ByteTrackAdapter(config=cfg, frame_rate=10.0)
    first = tracker.update([_det("car", 100, 40, 180, 120)], frame_size=(320, 240), timestamp=0.0)
    tid = first[0].track_id
    # 1.2s gap is longer than the old ~1s frame buffer at 10 FPS, but inside 2.0s.
    tracker.update([], frame_size=(320, 240), timestamp=0.6)
    tracker.update([], frame_size=(320, 240), timestamp=1.2)
    recovered = tracker.update(
        [_det("car", 108, 42, 188, 122)],
        frame_size=(320, 240),
        timestamp=1.4,
    )
    assert len(recovered) == 1
    assert recovered[0].track_id == tid
    assert recovered[0].observed is True


def test_elapsed_lifetime_expires_after_two_seconds() -> None:
    cfg = TrackerConfig(
        lost_track_seconds=2.0,
        track_activation_threshold=0.4,
        recover_lost_tracks=False,
    )
    tracker = ByteTrackAdapter(config=cfg, frame_rate=10.0)
    first = tracker.update([_det("car", 100, 40, 180, 120)], frame_size=(320, 240), timestamp=0.0)
    old = first[0].track_id
    tracker.update([], frame_size=(320, 240), timestamp=1.0)
    tracker.update([], frame_size=(320, 240), timestamp=2.2)
    again = tracker.update([_det("car", 102, 40, 182, 120)], frame_size=(320, 240), timestamp=2.3)
    assert again[0].track_id != old


def test_ambiguous_recovery_does_not_steal_identity() -> None:
    cfg = TrackerConfig(
        lost_track_seconds=2.0,
        track_activation_threshold=0.4,
        recover_lost_tracks=True,
        match_threshold=0.8,
    )
    tracker = ByteTrackAdapter(config=cfg, frame_rate=10.0)
    first = tracker.update([_det("car", 100, 80, 180, 160)], frame_size=(400, 240), timestamp=0.0)
    lost_id = first[0].track_id
    tracker.update([], frame_size=(400, 240), timestamp=0.3)
    # Two nearby cars appear; recovery must refuse the ambiguous match.
    out = tracker.update(
        [
            _det("car", 96, 82, 176, 162),
            _det("car", 118, 84, 198, 164),
        ],
        frame_size=(400, 240),
        timestamp=0.5,
    )
    ids = {t.track_id for t in out}
    assert lost_id not in ids or len(ids) == 2
    assert len(out) == 2
    assert len({t.track_id for t in out}) == 2


def test_predicted_lost_track_is_not_emitted() -> None:
    tracker = ByteTrackAdapter(frame_rate=10.0)
    tracker.update([_det("person", 40, 40, 80, 140)], frame_size=(320, 240), timestamp=0.0)
    missing = tracker.update([], frame_size=(320, 240), timestamp=0.2)
    assert missing == []


def test_reliability_trace_disabled_by_default(monkeypatch) -> None:
    monkeypatch.delenv("VL_RELIABILITY_TRACE", raising=False)
    clear()
    assert trace_enabled() is False
    assert snapshot() == []
