"""Read-only peek at Jackson occupancy state and the latest video lab job."""

from __future__ import annotations

import json
import sqlite3
import urllib.request
from pathlib import Path

DB = Path(__file__).resolve().parents[1] / "data" / "visionlayer.db"
BASE = "http://127.0.0.1:8024"


def main() -> None:
    con = sqlite3.connect(f"file:{DB.as_posix()}?mode=ro", uri=True)
    rows = con.execute(
        "SELECT state_key, value_json, updated_at FROM metric_state WHERE camera_id='cam_live_seattle_jackson'"
    ).fetchall()
    print("STATE")
    for key, raw, updated in rows:
        payload = json.loads(raw) if isinstance(raw, str) else raw
        print(key, "valid=", payload.get("valid"), "current=", payload.get("current"), "updated=", updated)
    cov = con.execute(
        "SELECT started_at, ended_at, last_seen_at, reason FROM metric_coverage_intervals WHERE camera_id='cam_live_seattle_jackson' ORDER BY started_at DESC LIMIT 3"
    ).fetchall()
    print("COVERAGE", cov)
    con.close()

    login = urllib.request.Request(
        BASE + "/api/v1/auth/login",
        data=json.dumps({"username": "admin", "password": "admin123"}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(login, timeout=20) as res:
        token = json.loads(res.read())["access_token"]
    req = urllib.request.Request(
        BASE + "/api/v1/video-lab/assets/vlab_3a278782bcc3/jobs",
        headers={"Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(req, timeout=20) as res:
        jobs = json.loads(res.read())
    latest = jobs[0] if jobs else {}
    print("JOB_KEYS", sorted(latest.keys()))
    print(json.dumps({k: latest.get(k) for k in ("id", "status", "run_id", "analysis_run_id", "job_id")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
