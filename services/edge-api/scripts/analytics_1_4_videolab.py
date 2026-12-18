"""Run one Video Lab analysis and read isolated metric samples. Does not touch production totals."""

from __future__ import annotations

import json
import time
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:8024"
OUT = Path(__file__).resolve().parents[1] / "data" / "analytics_1_4_videolab.json"


def req(method: str, path: str, token: str | None = None, body: dict | None = None, timeout: int = 60):
    data = None if body is None else json.dumps(body).encode()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(request, timeout=timeout) as res:
        raw = res.read()
        return json.loads(raw) if raw else None


def main() -> None:
    token = req("POST", "/api/v1/auth/login", body={"username": "admin", "password": "admin123"})["access_token"]
    assets = req("GET", "/api/v1/video-lab/assets", token)
    asset = assets[0]
    before = req("GET", "/api/v1/metrics/summary?scope=production&window=last_15m", token)
    job = req("POST", f"/api/v1/video-lab/assets/{asset['id']}/analyze?wait=true", token, timeout=300)
    run_id = job.get("analysis_run_id") or job.get("run_id")
    lab = None
    if run_id:
        lab = req(
            "GET",
            f"/api/v1/metrics/summary?scope=video_lab&analysis_run_id={run_id}&window=last_24h",
            token,
        )
    after = req("GET", "/api/v1/metrics/summary?scope=production&window=last_15m", token)
    report = {
        "asset_id": asset.get("id"),
        "asset_name": asset.get("name_he") or asset.get("name"),
        "job_status": job.get("status"),
        "run_id": run_id,
        "lab_totals": None if lab is None else lab.get("totals"),
        "lab_quality": None if lab is None else lab.get("quality"),
        "production_events_before": before.get("totals", {}).get("events_total"),
        "production_events_after": after.get("totals", {}).get("events_total"),
        "production_zone_entries_before": before.get("totals", {}).get("zone_entries"),
        "production_zone_entries_after": after.get("totals", {}).get("zone_entries"),
    }
    OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
