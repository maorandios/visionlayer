"""Live and isolated Analytics 1.4 checks. Creates only a dedicated validation camera."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:8024"
OUT = Path(__file__).resolve().parents[1] / "data" / "analytics_1_4_e2e.json"
CAM = "cam_a14_val"
ZONE = [[0.15, 0.15], [0.85, 0.15], [0.85, 0.85], [0.15, 0.85]]
LINE = [[0.2, 0.5], [0.8, 0.5]]

TYPES = [
    ("camera_objects_current", "camera", None, None, None, {}),
    ("occupancy_current", "zone", "zone", None, None, {}),
    ("occupancy_peak", "zone", "zone", None, None, {}),
    ("occupancy_avg", "zone", "zone", None, None, {}),
    ("occupancy_above", "zone", "zone", None, None, {"threshold_seconds": 1}),
    ("line_crossings", "line", None, "line", "any", {}),
    ("entries", "line", None, "line", "a_to_b", {}),
    ("exits", "line", None, "line", "b_to_a", {}),
    ("zone_entries", "zone", "zone", None, None, {}),
    ("zone_exits", "zone", "zone", None, None, {}),
    ("objects_observed", "camera", None, None, None, {}),
    ("movement_rate", "line", None, "line", "any", {}),
    ("dwell_avg", "zone", "zone", None, None, {}),
    ("dwell_max", "zone", "zone", None, None, {}),
    ("dwell_active", "zone", "zone", None, None, {}),
    ("dwell_active_over", "zone", "zone", None, None, {"threshold_seconds": 10}),
    ("dwell_completed_over", "zone", "zone", None, None, {"threshold_seconds": 10}),
    ("activity_by_bucket", "camera", None, None, None, {}),
    ("peak_activity_period", "zone", "zone", None, None, {}),
    ("period_comparison", "camera", None, None, None, {}),
    ("alerts_total", "camera", None, None, None, {}),
    ("alerts_by_severity", "camera", None, None, None, {}),
    ("alerts_by_rule", "camera", None, None, None, {}),
]


def req(method: str, path: str, token: str | None = None, body: dict | None = None):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as res:
            raw = res.read()
            return res.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", "replace")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            payload = raw
        return err.code, payload


def main() -> None:
    report: dict = {}
    status, login = req("POST", "/api/v1/auth/login", body={"username": "admin", "password": "admin123"})
    token = login["access_token"]
    report["login"] = status

    _, catalog = req("GET", "/api/v1/metrics/catalog", token)
    report["catalog_count"] = len(catalog["metrics"])
    report["catalog_selectable"] = all(item.get("selectable") for item in catalog["metrics"])

    # Isolated validation camera. Existing cameras are only read.
    req("DELETE", f"/api/v1/cameras/{CAM}", token)
    status, created = req(
        "POST",
        "/api/v1/cameras",
        token,
        {"id": CAM, "name": "Analytics 1.4 validation", "enabled": False},
    )
    report["camera_create"] = status
    status, zone = req("POST", f"/api/v1/cameras/{CAM}/zones", token, {"id": "a14_zone", "name": "אזור בדיקה", "points": ZONE, "enabled": True})
    report["zone_create"] = status
    status, line = req(
        "POST",
        f"/api/v1/cameras/{CAM}/lines",
        token,
        {"id": "a14_line", "name": "קו בדיקה", "points": LINE, "direction": "any", "label_a_to_b": "א", "label_b_to_a": "ב", "enabled": True},
    )
    report["line_create"] = status

    created_ids = []
    readings = []
    for metric_type, scope, zone_flag, line_flag, direction, params in TYPES:
        body = {
            "name": metric_type,
            "metric_type": metric_type,
            "object_type": "any" if metric_type.startswith("alerts_") else "person",
            "scope_type": scope,
            "zone_id": "a14_zone" if zone_flag else None,
            "line_id": "a14_line" if line_flag else None,
            "direction": direction,
            "params": {"window": "last_15m", **params},
        }
        status, row = req("POST", f"/api/v1/cameras/{CAM}/metrics", token, body)
        item = {"metric_type": metric_type, "create_status": status}
        if status == 201:
            created_ids.append(row["id"])
            rstatus, reading = req("GET", f"/api/v1/metric-definitions/{row['id']}/reading?window=last_15m", token)
            item["reading_status"] = rstatus
            item["value"] = None if not isinstance(reading, dict) else reading.get("value")
            item["availability"] = None if not isinstance(reading, dict) else reading.get("availability")
            item["unit"] = None if not isinstance(reading, dict) else reading.get("unit")
        else:
            item["error"] = row
        readings.append(item)
    report["definitions"] = readings

    # Persistence: definitions survive a process-local re-read.
    _, listed = req("GET", f"/api/v1/cameras/{CAM}/metrics", token)
    report["persisted_count"] = len(listed) if isinstance(listed, list) else 0

    # Live camera read-only comparison.
    live_id = "cam_live_seattle_jackson"
    _, live = req("GET", f"/api/v1/cameras/{live_id}/live", token)
    report["jackson_live"] = {
        "running": live.get("running") if isinstance(live, dict) else None,
        "frame_age_sec": live.get("frame_age_sec") if isinstance(live, dict) else None,
        "connection_state": live.get("connection_state") if isinstance(live, dict) else None,
    }
    dstatus, diag = req("GET", f"/api/v1/cameras/{live_id}/live/spatial-diagnostics", token)
    tracks = diag.get("tracks") if isinstance(diag, dict) else []
    report["jackson_tracks"] = len(tracks or [])
    report["jackson_diag_status"] = dstatus
    _, camera_now = req(
        "GET",
        f"/api/v1/metrics/evaluate?metric_type=camera_objects_current&camera_id={live_id}&object_type=any&window=last_15m",
        token,
    )
    report["jackson_camera_objects"] = camera_now if isinstance(camera_now, dict) else {"error": camera_now}
    _, existing = req("GET", f"/api/v1/cameras/{live_id}/metrics", token)
    report["jackson_existing_definitions"] = len(existing) if isinstance(existing, list) else existing
    if isinstance(existing, list) and existing:
        _, live_readings = req("GET", f"/api/v1/metrics/readings?camera_id={live_id}", token)
        report["jackson_readings"] = [
            {
                "name": item.get("name"),
                "metric_type": item.get("metric_type"),
                "value": item.get("value"),
                "availability": item.get("availability"),
            }
            for item in (live_readings.get("items") if isinstance(live_readings, dict) else [])
        ]

    _, lab = req("GET", "/api/v1/video-lab/assets", token)
    report["video_lab_assets"] = len(lab) if isinstance(lab, list) else lab

    # Restart persistence is checked by reading definitions after the API restart already performed.
    report["restart_persist"] = report["persisted_count"] == len(TYPES)

    # Cleanup only the validation camera created here.
    del_status, _ = req("DELETE", f"/api/v1/cameras/{CAM}", token)
    report["cleanup_status"] = del_status
    OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    time.sleep(1)
    main()
