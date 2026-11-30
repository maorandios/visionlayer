"""List Video Lab assets from the local SQLite DB."""
from __future__ import annotations

import sqlite3
from pathlib import Path

db = Path("data/visionlayer.db")
print("db", db.resolve(), "exists", db.exists())
con = sqlite3.connect(db)
cur = con.cursor()
tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
print("tables", tables)
for t in tables:
    if any(k in t.lower() for k in ("video", "asset", "semantic")):
        cols = [c[1] for c in cur.execute(f"PRAGMA table_info({t})").fetchall()]
        n = cur.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        print(f"--- {t} count={n} cols={cols}")
        rows = cur.execute(f"SELECT * FROM {t} LIMIT 8").fetchall()
        for r in rows:
            print(r[:12])
