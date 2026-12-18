"""Compare live Jackson occupancy with spatial diagnostics. Read only."""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:8024"
OUT = Path(__file__).resolve().parents[1] / "data" / "analytics_1_4_live.json"
CAM = "cam_live_seattle_jackson"


def req(path: str, token: str):
    request = urllib.request.Request(BASE + path, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=20) as res:
        return json.loads(res.read())


def main() -> None:
    login_req = urllib.request.Request(
        BASE + "/api/v1/auth/login",
        data=json.dumps({"username": "admin", "password": "admin123"}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(login_req, timeout=20) as res:
        token = json.loads(res.read())["access_token"]
    live = req(f"/api/v1/cameras/{CAM}/live", token)
    diag = req(f"/api/v1/cameras/{CAM}/live/spatial-diagnostics", token)
    zones = req(f"/api/v1/cameras/{CAM}/zones", token)
    lines = req(f"/api/v1/cameras/{CAM}/lines", token)
    tracks = diag.get("tracks") or []
    people = [t for t in tracks if str(t.get("class")) == "person"]
    vehicles = [t for t in tracks if str(t.get("class")) in {"car", "truck", "bus", "motorcycle", "bicycle"}]
    camera_any = req(f"/api/v1/metrics/evaluate?metric_type=camera_objects_current&camera_id={CAM}&object_type=any", token)
    camera_person = req(f"/api/v1/metrics/evaluate?metric_type=camera_objects_current&camera_id={CAM}&object_type=person", token)
    zone_reads = []
    for zone in zones:
        reading = req(
            f"/api/v1/metrics/evaluate?metric_type=occupancy_current&camera_id={CAM}&zone_id={zone['id']}&object_type=any",
            token,
        )
        zone_reads.append({"zone": zone["name"], "id": zone["id"], "value": reading.get("value"), "availability": reading.get("availability")})
    summary = req(f"/api/v1/metrics/summary?camera_id={CAM}&window=last_15m", token)
    report = {
        "live": {
            "running": live.get("running"),
            "connection_state": live.get("connection_state"),
            "frame_age_sec": live.get("frame_age_sec"),
            "received_fps": live.get("received_fps"),
        },
        "tracks": len(tracks),
        "people_tracks": len(people),
        "vehicle_tracks": len(vehicles),
        "camera_objects_any": {"value": camera_any.get("value"), "availability": camera_any.get("availability")},
        "camera_objects_person": {"value": camera_person.get("value"), "availability": camera_person.get("availability")},
        "zones": zone_reads,
        "lines": [{"id": line["id"], "name": line["name"]} for line in lines],
        "summary_15m": {
            "zone_entries": summary.get("totals", {}).get("zone_entries"),
            "zone_exits": summary.get("totals", {}).get("zone_exits"),
            "line_crossings": summary.get("totals", {}).get("line_crossings"),
            "quality": summary.get("quality"),
        },
        "match_camera_count": camera_any.get("value") == len({t.get("track_id") for t in tracks if t.get("track_id") is not None})
        if camera_any.get("availability") == "live"
        else None,
    }
    OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
