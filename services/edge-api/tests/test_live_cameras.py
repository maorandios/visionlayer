"""Phase 3.3 - live RTSP camera management, lifecycle, rules/events path and credential safety.

The decoder/YOLOX are replaced with in-memory fakes (the vision-side lifecycle has its own tests);
everything from the camera API through LiveCameraManager -> DetectionPipeline -> SQLite -> broadcast
is the real code.
"""

from __future__ import annotations

import asyncio
import json
import queue
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
from httpx import AsyncClient

from app.adapters.db import get_session_factory
from app.adapters.models import Camera, Event
from app.domain.live import manager as live_manager_mod
from app.domain.live import vision_gateway as vg

URL = "rtsp://admin:S3cretPw@127.0.0.1:8554/cam01"
WAREHOUSE = [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]]
FW, FH = 192, 108
PERSON_IN_ZONE = [80.0, 30.0, 110.0, 70.0]  # bottom-centre (95,70) -> (0.49, 0.65) inside the zone


class FakeSource:
    instances: list["FakeSource"] = []

    def __init__(self, camera_id, url, *, detection_fps=5.0, secrets=(), on_state_change=None, on_interruption=None, **kw):
        from sources.rtsp_live import ConnectionState

        self.CS = ConnectionState
        self.camera_id, self.url, self.secrets = camera_id, url, secrets
        self._cb, self._int = on_state_change, on_interruption
        self._det = detection_fps
        self._q: queue.Queue = queue.Queue()
        self.state = ConnectionState.DISABLED
        self.epoch = 0
        self.started = 0
        self.stopped = 0
        self.latest = None
        FakeSource.instances.append(self)

    detection_fps = property(lambda self: self._det)

    def _set(self, new):
        old, self.state = self.state, new
        if self._cb and old != new:
            self._cb(old, new, {})

    def start(self):
        self.started += 1
        self._set(self.CS.CONNECTING)

    def stop(self, timeout=8.0):
        if self.state != self.CS.DISABLED or not self.stopped:
            self.stopped = max(self.stopped, 1)  # the real stop() is idempotent; count releases once
        self._set(self.CS.DISABLED)
        return True

    def set_detection_fps(self, f):
        self._det = f

    def get_analysis_frame(self, timeout=0.5):
        try:
            return self._q.get(timeout=min(timeout, 0.1))
        except queue.Empty:
            return None

    def latest_frame(self):
        return self.latest

    def snapshot(self):
        return {
            "source_id": self.camera_id, "session_id": "s1", "state": self.state.value, "epoch": self.epoch,
            "stream": {"width": FW, "height": FH, "fps": 25.0, "codec": "h264"}, "received_fps": 25.0,
            "queue_depth": self._q.qsize(), "queue_max": 2, "frame_age_sec": 0.01, "last_frame_unix": time.time(),
            "online_for_sec": 1.0, "detection_fps_target": self._det, "consecutive_failures": 0, "last_error": None,
            "counters": {k: 0 for k in ("received_frames", "decoded_frames", "truncated_frames", "selected_for_analysis",
                                        "skipped_by_rate", "dropped_frames", "reconnect_count", "connect_attempts")},
            "threads_alive": 2 if self.state != self.CS.DISABLED else 0,
        }

    # test controls
    def go_online(self):
        self.epoch += 1
        self._set(self.CS.ONLINE)

    def interrupt(self):
        self._set(self.CS.RECONNECTING)
        if self._int:
            self._int(self.epoch)

    def feed(self, detections=None):
        img = np.zeros((FH, FW, 3), dtype=np.uint8)
        wall = time.time()
        fr = SimpleNamespace(
            seq=len(self._q.queue) + 1, epoch=self.epoch, mono=time.monotonic(),
            packet=SimpleNamespace(image_bgr=img, width=FW, height=FH, wall_time_unix=wall),
            detections=detections or [],
        )
        self.latest = fr
        self._q.put(fr)
        return fr


class FakeProcessor:
    instances: list["FakeProcessor"] = []

    def __init__(self, camera_id, **kw):
        self.camera_id = camera_id
        self.counters = SimpleNamespace(yolox_inferences=0, duplicate_yolox_inferences=0)
        self.resets = 0
        self.warmed = 0
        self.mean_infer_ms = 1.0
        FakeProcessor.instances.append(self)

    def warm(self):
        self.warmed += 1

    def reset(self):
        self.resets += 1

    def set_detection_fps(self, f):
        pass

    def process(self, frame):
        from detection_contract import build_detection

        self.counters.yolox_inferences += 1
        dets = [
            build_detection(
                camera_id=self.camera_id, class_name="person", confidence=0.9, bbox=list(b),
                timestamp=frame.packet.wall_time_unix, source="rtsp", track_id=7, frame_size=(FW, FH),
                frame_index=frame.seq,
            )
            for b in frame.detections
        ]
        return SimpleNamespace(
            seq=frame.seq, epoch=frame.epoch, width=FW, height=FH, wall_time_unix=frame.packet.wall_time_unix,
            detections=dets, boxes=[{"track_id": 7, "class": "person", "confidence": 0.9, "bbox": list(b)} for b in frame.detections],
            infer_ms=1.0, track_ms=0.1,
        )


@pytest.fixture(autouse=True)
def fakes(monkeypatch):
    FakeSource.instances.clear()
    FakeProcessor.instances.clear()
    monkeypatch.setattr(vg, "create_live_rtsp_source", lambda cid, url, **kw: FakeSource(cid, url, **kw))
    monkeypatch.setattr(vg, "create_live_frame_processor", lambda cid, **kw: FakeProcessor(cid, **kw))
    sent: list[dict] = []

    async def fake_broadcast(payload):
        sent.append(payload)

    monkeypatch.setattr(live_manager_mod, "broadcast_event_created", fake_broadcast)
    return SimpleNamespace(sent=sent)


def _manager(client: AsyncClient):
    return client._transport.app.state.live_manager  # type: ignore[attr-defined]


async def _wait(pred, timeout=6.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        await asyncio.sleep(0.05)
    return pred()


async def _create(client, headers, **over):
    body = {"id": "cam_live", "name": "מצלמה חיה", "rtsp_url": URL, "detection_fps": 5, "enabled": True}
    body.update(over)
    return await client.post("/api/v1/cameras", headers=headers, json=body)


async def _rule(client, headers):
    z = await client.post(
        "/api/v1/cameras/cam_live/zones", headers=headers,
        json={"id": "wh", "name": "אזור", "points": WAREHOUSE, "enabled": True},
    )
    assert z.status_code == 201, z.text
    r = await client.post(
        "/api/v1/rules", headers=headers,
        json={
            "id": "r1", "name": "אדם באזור", "enabled": True,
            "conditions": {"object_classes": ["person"], "camera_id": "cam_live", "zone_id": "wh",
                           "min_duration_seconds": 0, "schedule": {"from": "00:00", "to": "23:59"}},
            "actions": [{"type": "push_notification"}], "cooldown_seconds": 60,
        },
    )
    assert r.status_code == 201, r.text


# --------------------------------------------------------------------------- camera management
@pytest.mark.asyncio
async def test_create_rtsp_camera_never_exposes_or_stores_plain_credentials(client, auth_headers):
    r = await _create(client, auth_headers)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["source_type"] == "rtsp" and body["has_credentials"] is True
    assert body["rtsp_url_masked"] == "rtsp://127.0.0.1:8554/cam01"
    assert body["detection_fps"] == 5
    for text in (r.text, (await client.get("/api/v1/cameras", headers=auth_headers)).text,
                 (await client.get("/api/v1/cameras/cam_live", headers=auth_headers)).text,
                 (await client.get("/api/v1/cameras/cam_live/live", headers=auth_headers)).text):
        assert "S3cretPw" not in text and "admin:" not in text
    async with get_session_factory()() as s:
        cam = await s.get(Camera, "cam_live")
        stored = json.dumps([cam.rtsp_url_encrypted, cam.username_encrypted, cam.password_encrypted])
        assert "S3cretPw" not in stored and "admin" not in stored
        assert cam.rtsp_url_encrypted and cam.password_encrypted
        assert cam.detection_fps == 5


@pytest.mark.asyncio
async def test_invalid_rtsp_url_is_rejected_with_hebrew_message(client, auth_headers):
    for bad in ("http://x/y", "rtsp://", "rtsp://host:99999/x", "not a url"):
        r = await _create(client, auth_headers, rtsp_url=bad, id=None)
        assert r.status_code == 422, (bad, r.text)
        assert any("\u0590" <= ch <= "\u05ff" for ch in r.text)
    assert (await client.get("/api/v1/cameras", headers=auth_headers)).json() == []


@pytest.mark.asyncio
async def test_update_credentials_and_url_restart_single_worker(client, auth_headers):
    await _create(client, auth_headers)
    assert await _wait(lambda: len(FakeSource.instances) == 1)
    r = await client.patch("/api/v1/cameras/cam_live", headers=auth_headers, json={"rtsp_password": "NewPw999"})
    assert r.status_code == 200 and "NewPw999" not in r.text
    assert await _wait(lambda: len(FakeSource.instances) == 2)  # reconnect with new credentials
    assert FakeSource.instances[0].stopped == 1
    assert "NewPw999" in FakeSource.instances[1].url  # in-memory only
    # a pure rename must not touch the running worker
    await client.patch("/api/v1/cameras/cam_live", headers=auth_headers, json={"name": "שם חדש"})
    assert len(FakeSource.instances) == 2 and FakeSource.instances[1].stopped == 0
    # fps change is applied live without reconnecting
    await client.patch("/api/v1/cameras/cam_live", headers=auth_headers, json={"detection_fps": 8})
    assert len(FakeSource.instances) == 2 and FakeSource.instances[1].detection_fps == 8


# --------------------------------------------------------------------------- lifecycle
@pytest.mark.asyncio
async def test_enable_disable_lifecycle_has_no_duplicate_workers(client, auth_headers):
    await _create(client, auth_headers)
    mgr = _manager(client)
    assert mgr.running_ids() == ["cam_live"]
    for _ in range(3):  # idempotent enable / start
        await client.post("/api/v1/cameras/cam_live/enable", headers=auth_headers)
        await client.post("/api/v1/cameras/cam_live/live/start", headers=auth_headers)
    assert len(FakeSource.instances) == 1 and FakeSource.instances[0].started == 1

    r = await client.post("/api/v1/cameras/cam_live/disable", headers=auth_headers)
    assert r.status_code == 200 and r.json()["enabled"] is False and r.json()["status"] == "offline"
    assert mgr.running_ids() == [] and FakeSource.instances[0].stopped == 1
    live = (await client.get("/api/v1/cameras/cam_live/live", headers=auth_headers)).json()
    assert live["running"] is False and live["connection_state"] == "disabled"

    r = await client.post("/api/v1/cameras/cam_live/live/start", headers=auth_headers)  # re-enable resumes
    assert r.json() == {"camera_id": "cam_live", "enabled": True, "running": True}
    assert len(FakeSource.instances) == 2
    await client.post("/api/v1/cameras/cam_live/live/stop", headers=auth_headers)
    assert mgr.running_ids() == []
    assert all(t.name != "live-cam_live" for t in threading.enumerate())  # analysis thread joined


@pytest.mark.asyncio
async def test_backend_restart_restores_enabled_cameras_once(client, auth_headers):
    await _create(client, auth_headers)
    await _create(client, auth_headers, id="cam_off", name="כבויה", enabled=False)
    mgr = _manager(client)
    assert mgr.running_ids() == ["cam_live"]
    await mgr.shutdown()  # simulate process stop
    assert mgr.running_ids() == []
    assert await mgr.start_all_enabled() == 1  # simulate boot
    assert await mgr.start_all_enabled() == 1  # a second pass must not duplicate
    assert mgr.running_ids() == ["cam_live"]
    live_sources = [s for s in FakeSource.instances if s.started and not s.stopped]
    assert len(live_sources) == 1


@pytest.mark.asyncio
async def test_delete_camera_releases_worker(client, auth_headers):
    await _create(client, auth_headers)
    assert (await client.delete("/api/v1/cameras/cam_live", headers=auth_headers)).status_code == 204
    assert _manager(client).running_ids() == []
    assert FakeSource.instances[0].stopped == 1


@pytest.mark.asyncio
async def test_connection_state_is_persisted_to_camera_status(client, auth_headers):
    await _create(client, auth_headers)
    src = FakeSource.instances[0]

    async def status():
        return (await client.get("/api/v1/cameras/cam_live", headers=auth_headers)).json()["status"]

    async def wait_status(expected):
        for _ in range(100):
            if await status() == expected:
                return True
            await asyncio.sleep(0.05)
        return False

    assert await wait_status("connecting")
    src.go_online()
    assert await wait_status("online")
    src.interrupt()
    assert await wait_status("connecting")  # reconnecting maps to the existing vocabulary
    src._set(src.CS.OFFLINE)
    assert await wait_status("offline")
    src._set(src.CS.ERROR)
    assert await wait_status("source_error")


# --------------------------------------------------------------------------- rules / events path
@pytest.mark.asyncio
async def test_live_detection_creates_persisted_event_with_snapshot_and_broadcast(client, auth_headers, fakes):
    await _create(client, auth_headers)
    await _rule(client, auth_headers)
    src = FakeSource.instances[0]
    src.go_online()
    src.feed([PERSON_IN_ZONE])
    assert await _wait(lambda: len(fakes.sent) >= 1)

    events = (await client.get("/api/v1/events", headers=auth_headers)).json()
    assert len(events) == 1
    ev = events[0]
    assert ev["camera_id"] == "cam_live" and ev["rule_id"] == "r1" and ev["object_class"] == "person"
    assert ev["zone_id"] == "wh"
    assert fakes.sent[0]["id"] == ev["id"]  # delivered to the WebSocket broadcaster
    async with get_session_factory()() as s:
        row = await s.get(Event, ev["id"])
        assert row.payload_json["live"] is True
        assert row.payload_json["clip_unavailable_reason"] == "live_source_no_recorder"
        assert row.payload_json["detection"]["bbox"] == PERSON_IN_ZONE
        assert row.media_status == "snapshot_only" and row.snapshot_path
    snap = await client.get(f"/api/v1/events/{ev['id']}/snapshot", headers=auth_headers)
    assert snap.status_code == 200 and snap.headers["content-type"].startswith("image/jpeg")
    diag = (await client.get("/api/v1/cameras/cam_live/live", headers=auth_headers)).json()
    assert diag["events_created"] == 1 and diag["event_latency_ms"]["count"] == 1
    assert diag["yolox_inference_count"] >= 1 and diag["duplicate_inference_count"] == 0


@pytest.mark.asyncio
async def test_interruption_resets_state_without_inventing_exit_events(client, auth_headers, fakes):
    await _create(client, auth_headers)
    await _rule(client, auth_headers)
    src = FakeSource.instances[0]
    proc = FakeProcessor.instances[0]
    src.go_online()
    src.feed([PERSON_IN_ZONE])
    assert await _wait(lambda: len(fakes.sent) == 1)
    before = len((await client.get("/api/v1/events", headers=auth_headers)).json())

    src.interrupt()  # publisher died while a person stood in the zone
    assert await _wait(lambda: proc.resets >= 1)
    await asyncio.sleep(0.3)
    events = (await client.get("/api/v1/events", headers=auth_headers)).json()
    assert len(events) == before  # no artificial zone_exit / alert on disconnect
    assert not any(e.get("event_type") == "zone_exit" for e in events)

    src.go_online()  # reconnect -> fresh epoch resets again before the first frame is analysed
    resets_before = proc.resets
    src.feed([])
    assert await _wait(lambda: proc.resets > resets_before)


@pytest.mark.asyncio
async def test_stale_frames_are_dropped_not_analysed(client, auth_headers):
    await _create(client, auth_headers)
    src = FakeSource.instances[0]
    proc = FakeProcessor.instances[0]
    src.go_online()
    fr = src.feed([])
    fr.mono = time.monotonic() - 10  # analysis fell far behind
    assert await _wait(lambda: _manager(client).get("cam_live").stale_dropped >= 1)
    assert proc.counters.yolox_inferences == 0


# --------------------------------------------------------------------------- preview + diagnostics
@pytest.mark.asyncio
async def test_preview_frame_is_authenticated_bounded_and_not_reencoded_per_request(client, auth_headers):
    await _create(client, auth_headers)
    src = FakeSource.instances[0]
    src.go_online()
    assert (await client.get("/api/v1/cameras/cam_live/live/frame.jpg", headers=auth_headers)).status_code == 404
    src.feed([])
    anon = await client.get("/api/v1/cameras/cam_live/live/frame.jpg")
    assert anon.status_code in (401, 403)
    r = await client.get("/api/v1/cameras/cam_live/live/frame.jpg?overlay=1", headers=auth_headers)
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert r.content[:2] == b"\xff\xd8" and r.headers["cache-control"] == "no-store"
    assert "x-vl-frame-seq" in r.headers and "x-vl-frame-age-ms" in r.headers
    worker = _manager(client).get("cam_live")
    for _ in range(20):  # a burst of polls is served from the rate-limit cache
        await client.get("/api/v1/cameras/cam_live/live/frame.jpg?overlay=1", headers=auth_headers)
    assert worker.preview_requests >= 21 and worker.preview_encodes <= 3


@pytest.mark.asyncio
async def test_runtime_diagnostics_list_live_cameras_without_credentials(client, auth_headers):
    await _create(client, auth_headers)
    FakeSource.instances[0].go_online()
    r = await client.get("/api/v1/dev/runtime", headers=auth_headers)
    assert r.status_code == 200
    live = r.json()["live_cameras"]
    assert len(live) == 1 and live[0]["camera_id"] == "cam_live" and live[0]["connection_state"] == "online"
    for key in ("received_frames", "analyzed_frames", "yolox_inference_count", "dropped_frames",
                "duplicate_inference_count", "received_fps", "detection_fps_actual", "queue_depth",
                "frame_age_sec", "reconnect_count", "last_error", "execution_provider"):
        assert key in live[0], key
    assert "S3cretPw" not in r.text


# --------------------------------------------------------------------------- connection test endpoint
@pytest.mark.asyncio
async def test_connection_test_endpoint(client, auth_headers, monkeypatch):
    seen = {}

    def ok_probe(url, timeout=8.0):
        seen["url"] = url
        return {"width": 1280, "height": 720, "fps": 25.0, "codec": "h264"}

    monkeypatch.setattr(vg, "probe_rtsp_stream", ok_probe)
    r = await client.post("/api/v1/cameras/rtsp/test", headers=auth_headers, json={"rtsp_url": URL})
    body = r.json()
    assert r.status_code == 200 and body["ok"] is True and body["width"] == 1280 and body["codec"] == "h264"
    assert "S3cretPw" not in r.text and body["url"] == "rtsp://127.0.0.1:8554/cam01"
    assert "S3cretPw" in seen["url"]  # credentials reach the decoder, never the response

    from sources.rtsp_live import RtspProbeError

    def bad_probe(url, timeout=8.0):
        raise RtspProbeError("auth_failed", f"401 for {url}")

    monkeypatch.setattr(vg, "probe_rtsp_stream", bad_probe)
    r = await client.post("/api/v1/cameras/rtsp/test", headers=auth_headers, json={"rtsp_url": URL})
    body = r.json()
    assert body["ok"] is False and body["code"] == "auth_failed" and "S3cretPw" not in r.text
    assert any("\u0590" <= ch <= "\u05ff" for ch in body["message_he"])

    r = await client.post("/api/v1/cameras/rtsp/test", headers=auth_headers, json={"rtsp_url": "ftp://x"})
    assert r.status_code == 422
    r = await client.post("/api/v1/cameras/rtsp/test", json={"rtsp_url": URL})
    assert r.status_code in (401, 403)


@pytest.mark.asyncio
async def test_non_rtsp_camera_unaffected(client, auth_headers):
    r = await client.post("/api/v1/cameras", headers=auth_headers, json={"id": "cam_plain", "name": "רגילה"})
    assert r.status_code == 201 and r.json()["source_type"] == "other" and r.json()["rtsp_url_masked"] is None
    assert _manager(client).running_ids() == []
    r = await client.get("/api/v1/cameras/cam_plain/live", headers=auth_headers)
    assert r.status_code == 422  # not an RTSP camera


def test_secret_box_roundtrip_and_tamper_safe():
    from app.core.secrets_box import decrypt_secret, encrypt_secret

    enc = encrypt_secret("S3cretPw")
    assert enc != "S3cretPw" and "S3cretPw" not in enc
    assert decrypt_secret(enc) == "S3cretPw"
    assert encrypt_secret("S3cretPw") != enc  # random IV
    assert decrypt_secret(None) is None
