import sqlite3
from pathlib import Path

con = sqlite3.connect(f"file:{(Path(__file__).resolve().parents[1] / 'data' / 'visionlayer.db').as_posix()}?mode=ro", uri=True)
rid = "vjob_a6e574f1f885"
print("samples for job", con.execute("SELECT COUNT(*) FROM metric_samples WHERE analysis_run_id=?", (rid,)).fetchone())
print("any recent samples", con.execute("SELECT scope, analysis_run_id, metric_type, bucket, value, bucket_start FROM metric_samples ORDER BY updated_at DESC LIMIT 8").fetchall())
print("ledger recent", con.execute("SELECT source_key, created_at FROM metric_ledger ORDER BY created_at DESC LIMIT 5").fetchall())
con.close()
