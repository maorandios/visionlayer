"""Verify analytics schema upgrade idempotence and isolated backup restore. Does not touch the operational DB."""

from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path

from sqlalchemy import create_engine

import app.adapters.models  # noqa: F401
from app.adapters.db import Base
from app.domain.metrics.schema_upgrade import upgrade_analytics_schema

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
BACKUP = DATA / "visionlayer_pre_analytics1.bak.db"
WORK = DATA / "analytics_1_4_migrate"
OUT = DATA / "analytics_1_4_migrate.json"


def _counts(path: Path) -> dict:
    con = sqlite3.connect(path)
    tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    out = {"tables": sorted(tables)}
    for table in ("metric_samples", "metric_ledger", "metric_definitions", "zones", "lines", "events"):
        if table in tables:
            out[table] = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    if "metric_samples" in tables:
        cols = [row[1] for row in con.execute("PRAGMA table_info(metric_samples)")]
        out["sample_columns"] = cols
    con.close()
    wal = Path(str(path) + "-wal")
    out["db_bytes"] = path.stat().st_size
    out["wal_bytes"] = wal.stat().st_size if wal.exists() else 0
    return out


def main() -> None:
    WORK.mkdir(parents=True, exist_ok=True)
    report: dict = {"backup_exists": BACKUP.exists()}
    if not BACKUP.exists():
        OUT.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report))
        return

    restored = WORK / "restored_pre_analytics1.db"
    shutil.copy2(BACKUP, restored)
    report["backup"] = _counts(BACKUP)
    report["restored_copy"] = _counts(restored)

    engine = create_engine(f"sqlite:///{restored.as_posix()}")
    Base.metadata.create_all(engine)
    with engine.begin() as conn:
        upgrade_analytics_schema(conn)
        upgrade_analytics_schema(conn)
    engine.dispose()
    report["after_upgrade_twice"] = _counts(restored)
    report["new_tables_present"] = all(
        name in report["after_upgrade_twice"]["tables"]
        for name in (
            "geometry_revisions",
            "metric_occupancy_segments",
            "metric_coverage_intervals",
            "metric_dwell_sessions",
            "metric_display_prefs",
        )
    )

    # WAL-aware copy of the restored file after a write, still isolated.
    con = sqlite3.connect(restored)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE IF NOT EXISTS restore_probe (id INTEGER)")
    con.execute("INSERT INTO restore_probe (id) VALUES (1)")
    con.commit()
    wal_copy = WORK / "wal_consistent.db"
    dest = sqlite3.connect(wal_copy)
    con.backup(dest)
    dest.close()
    con.close()
    report["wal_backup_copy"] = _counts(wal_copy)
    probe = sqlite3.connect(wal_copy)
    report["wal_backup_probe"] = probe.execute("SELECT COUNT(*) FROM restore_probe").fetchone()[0]
    probe.close()
    report["note"] = (
        "Restoring the pre-migration backup discards records created after that backup "
        "unless those records are preserved separately. This check restored only an isolated copy."
    )
    OUT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
