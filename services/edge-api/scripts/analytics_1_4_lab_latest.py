import json
import sqlite3
import urllib.request
from pathlib import Path

con = sqlite3.connect(f"file:{(Path(__file__).resolve().parents[1] / 'data' / 'visionlayer.db').as_posix()}?mode=ro", uri=True)
run = con.execute("SELECT id FROM video_analysis_runs ORDER BY created_at DESC LIMIT 1").fetchone()[0]
print("run", run)
print(con.execute("SELECT metric_type, bucket, SUM(value), SUM(count) FROM metric_samples WHERE analysis_run_id=? GROUP BY 1,2", (run,)).fetchall())
print("minute unique", con.execute("SELECT SUM(value) FROM metric_samples WHERE analysis_run_id=? AND metric_type='unique_objects' AND bucket='minute'", (run,)).fetchone())
con.close()

login = urllib.request.Request(
    "http://127.0.0.1:8024/api/v1/auth/login",
    data=json.dumps({"username": "admin", "password": "admin123"}).encode(),
    headers={"Content-Type": "application/json"},
    method="POST",
)
with urllib.request.urlopen(login, timeout=20) as res:
    token = json.loads(res.read())["access_token"]
req = urllib.request.Request(
    f"http://127.0.0.1:8024/api/v1/metrics/summary?scope=video_lab&analysis_run_id={run}",
    headers={"Authorization": f"Bearer {token}"},
)
with urllib.request.urlopen(req, timeout=20) as res:
    summary = json.loads(res.read())
print(json.dumps({"totals": summary.get("totals"), "dwell": summary.get("dwell")}, ensure_ascii=False))
