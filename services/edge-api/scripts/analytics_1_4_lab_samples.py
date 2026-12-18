import sqlite3
from pathlib import Path

con = sqlite3.connect(f"file:{(Path(__file__).resolve().parents[1] / 'data' / 'visionlayer.db').as_posix()}?mode=ro", uri=True)
print("lab samples", con.execute("SELECT scope, analysis_run_id, metric_type, bucket, SUM(value) FROM metric_samples WHERE scope='video_lab' GROUP BY 1,2,3,4 ORDER BY analysis_run_id DESC LIMIT 20").fetchall())
print("latest lab runs", con.execute("SELECT id, status FROM video_analysis_runs ORDER BY created_at DESC LIMIT 5").fetchall() if True else None)
print("tables", [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '%video%'")])
con.close()
