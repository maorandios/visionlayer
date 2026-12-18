"""Read the latest Video Lab run metrics without starting another analysis."""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:8024"
OUT = Path(__file__).resolve().parents[1] / "data" / "analytics_1_4_videolab.json"


def req(path: str, token: str):
    request = urllib.request.Request(BASE + path, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=30) as res:
        return json.loads(res.read())


def main() -> None:
    login = urllib.request.Request(
        BASE + "/api/v1/auth/login",
        data=json.dumps({"username": "admin", "password": "admin123"}).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(login, timeout=20) as res:
        token = json.loads(res.read())["access_token"]
    jobs = req("/api/v1/video-lab/assets/vlab_3a278782bcc3/jobs", token)
    job = jobs[0]
    run_id = job.get("benchmark_run_id")
    runs = req("/api/v1/video-lab/assets/vlab_3a278782bcc3/runs", token)
    if not run_id and runs:
        run_id = runs[0].get("id")
    lab = None
    if run_id:
        lab = req(f"/api/v1/metrics/summary?scope=video_lab&analysis_run_id={run_id}", token)
    report = {
        "job_id": job.get("id"),
        "job_status": job.get("status"),
        "run_id": run_id,
        "job_metrics": job.get("metrics"),
        "lab_totals": None if not lab else lab.get("totals"),
        "lab_dwell": None if not lab else lab.get("dwell"),
        "runs_available": len(runs) if isinstance(runs, list) else 0,
    }
    OUT.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
