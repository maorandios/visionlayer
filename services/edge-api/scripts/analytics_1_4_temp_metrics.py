"""Create or remove temporary Jackson metrics used only for visual validation."""

from __future__ import annotations

import json
import sys
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8024"
CAM = "cam_live_seattle_jackson"
PREFIX = "A14 "


def req(method: str, path: str, token: str, body: dict | None = None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(
        BASE + path,
        data=data,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as res:
            raw = res.read()
            return res.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as err:
        return err.code, err.read().decode("utf-8", "replace")


def token() -> str:
    request = urllib.request.Request(
        BASE + "/api/v1/auth/login",
        data=json.dumps({"username": "admin", "password": "admin123"}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=20) as res:
        return json.loads(res.read())["access_token"]


def main() -> None:
    tok = token()
    _, existing = req("GET", f"/api/v1/cameras/{CAM}/metrics", tok)
    temps = [row for row in existing if str(row.get("name", "")).startswith(PREFIX)]
    if sys.argv[1:] == ["cleanup"]:
        for row in temps:
            req("DELETE", f"/api/v1/metric-definitions/{row['id']}", tok)
        print(json.dumps({"deleted": len(temps)}))
        return
    zones = req("GET", f"/api/v1/cameras/{CAM}/zones", tok)[1]
    lines = req("GET", f"/api/v1/cameras/{CAM}/lines", tok)[1]
    zone_id = zones[0]["id"]
    line_id = lines[0]["id"]
    specs = [
        {"name": PREFIX + "תפוסה", "metric_type": "occupancy_current", "object_type": "any", "scope_type": "zone", "zone_id": zone_id, "params": {"window": "last_15m"}},
        {"name": PREFIX + "כניסות", "metric_type": "zone_entries", "object_type": "any", "scope_type": "zone", "zone_id": zone_id, "params": {"window": "last_15m"}},
        {"name": PREFIX + "חציות", "metric_type": "line_crossings", "object_type": "any", "scope_type": "line", "line_id": line_id, "direction": "any", "params": {"window": "last_15m"}},
        {"name": PREFIX + "השוואה", "metric_type": "period_comparison", "object_type": "any", "scope_type": "zone", "zone_id": zone_id, "params": {"window": "last_15m"}},
        {"name": PREFIX + "סף שהייה", "metric_type": "dwell_completed_over", "object_type": "person", "scope_type": "zone", "zone_id": zone_id, "params": {"window": "last_15m", "threshold_seconds": 30}},
    ]
    created = []
    for spec in specs:
        status, row = req("POST", f"/api/v1/cameras/{CAM}/metrics", tok, spec)
        created.append({"status": status, "name": spec["name"], "id": None if not isinstance(row, dict) else row.get("id"), "error": None if status == 201 else row})
    print(json.dumps(created, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
