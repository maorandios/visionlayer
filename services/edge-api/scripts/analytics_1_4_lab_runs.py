import sqlite3
from pathlib import Path

con = sqlite3.connect(f"file:{(Path(__file__).resolve().parents[1] / 'data' / 'visionlayer.db').as_posix()}?mode=ro", uri=True)
print(con.execute("SELECT id, job_id, status FROM video_analysis_runs ORDER BY created_at DESC LIMIT 5").fetchall())
print("samples by run", con.execute("SELECT analysis_run_id, metric_type, SUM(value) FROM metric_samples WHERE scope='video_lab' AND bucket='hour' GROUP BY 1,2 ORDER BY analysis_run_id DESC LIMIT 20").fetchall())
con.close()
