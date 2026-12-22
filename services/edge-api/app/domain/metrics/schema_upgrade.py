"""Additive analytics schema upgrade for databases created before Analytics 1.0.

``Base.metadata.create_all`` creates missing tables but does not add columns to
existing SQLite tables. This upgrade is idempotent and preserves every row.
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection


def _columns(conn: Connection, table: str) -> set[str]:
    rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
    return {str(r[1]) for r in rows}


def _add_column(conn: Connection, table: str, column: str, ddl: str) -> None:
    if column not in _columns(conn, table):
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {ddl}"))


def upgrade_analytics_schema(conn: Connection) -> None:
    inspector = inspect(conn)
    tables = set(inspector.get_table_names())

    if "zones" in tables:
        _add_column(conn, "zones", "revision", "revision INTEGER NOT NULL DEFAULT 1")
    if "lines" in tables:
        _add_column(conn, "lines", "revision", "revision INTEGER NOT NULL DEFAULT 1")
    if "metric_samples" in tables:
        _add_column(conn, "metric_samples", "geometry_revision", "geometry_revision INTEGER")
    if "metric_definitions" in tables:
        _add_column(conn, "metric_definitions", "geometry_revision", "geometry_revision INTEGER")
        _add_column(conn, "metric_definitions", "params_json", "params_json JSON NOT NULL DEFAULT '{}'")
        _add_column(conn, "metric_definitions", "display_order", "display_order INTEGER NOT NULL DEFAULT 0")

    # Snapshot current geometry as revision 1 when no revision row exists yet.
    if "geometry_revisions" in tables and "zones" in tables:
        zones = conn.execute(text("SELECT id, camera_id, name, points_json, revision FROM zones")).fetchall()
        for zone_id, camera_id, name, points, revision in zones:
            exists = conn.execute(
                text(
                    "SELECT 1 FROM geometry_revisions WHERE geometry_kind='zone' AND geometry_id=:gid AND revision=:rev"
                ),
                {"gid": zone_id, "rev": int(revision or 1)},
            ).fetchone()
            if exists:
                continue
            payload = points if isinstance(points, str) else json.dumps(points)
            conn.execute(
                text(
                    "INSERT INTO geometry_revisions "
                    "(id, geometry_kind, geometry_id, camera_id, revision, name, points_json, created_at) "
                    "VALUES (:id, 'zone', :gid, :cam, :rev, :name, :points, :created)"
                ),
                {
                    "id": f"grev_{uuid.uuid4().hex[:16]}",
                    "gid": zone_id,
                    "cam": camera_id,
                    "rev": int(revision or 1),
                    "name": name,
                    "points": payload,
                    "created": datetime.now(UTC).isoformat(),
                },
            )
    if "geometry_revisions" in tables and "lines" in tables:
        lines = conn.execute(text("SELECT id, camera_id, name, points_json, revision FROM lines")).fetchall()
        for line_id, camera_id, name, points, revision in lines:
            exists = conn.execute(
                text(
                    "SELECT 1 FROM geometry_revisions WHERE geometry_kind='line' AND geometry_id=:gid AND revision=:rev"
                ),
                {"gid": line_id, "rev": int(revision or 1)},
            ).fetchone()
            if exists:
                continue
            payload = points if isinstance(points, str) else json.dumps(points)
            conn.execute(
                text(
                    "INSERT INTO geometry_revisions "
                    "(id, geometry_kind, geometry_id, camera_id, revision, name, points_json, created_at) "
                    "VALUES (:id, 'line', :gid, :cam, :rev, :name, :points, :created)"
                ),
                {
                    "id": f"grev_{uuid.uuid4().hex[:16]}",
                    "gid": line_id,
                    "cam": camera_id,
                    "rev": int(revision or 1),
                    "name": name,
                    "points": payload,
                    "created": datetime.now(UTC).isoformat(),
                },
            )

    if "event_evidence" not in tables:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS event_evidence (
                    event_id VARCHAR(64) PRIMARY KEY,
                    camera_id VARCHAR(64) NOT NULL,
                    status VARCHAR(32) NOT NULL DEFAULT 'pending',
                    clip_path VARCHAR(500),
                    snapshot_path VARCHAR(500),
                    original_snapshot_path VARCHAR(500),
                    requested_pre_sec FLOAT NOT NULL DEFAULT 10,
                    requested_post_sec FLOAT NOT NULL DEFAULT 15,
                    available_pre_sec FLOAT,
                    available_post_sec FLOAT,
                    clip_start_at DATETIME,
                    clip_end_at DATETIME,
                    event_at DATETIME,
                    duration_sec FLOAT,
                    file_size INTEGER,
                    codec VARCHAR(64),
                    width INTEGER,
                    height INTEGER,
                    failure_reason TEXT,
                    context_json JSON NOT NULL DEFAULT '{}',
                    created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
                    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL
                )
                """
            )
        )
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_event_evidence_camera_id ON event_evidence (camera_id)"))
        conn.execute(text("CREATE INDEX IF NOT EXISTS ix_event_evidence_status ON event_evidence (status)"))

    if "settings" in tables:
        row = conn.execute(text("SELECT key FROM settings WHERE key='metrics_minute_since'")).fetchone()
        if row is None:
            conn.execute(
                text("INSERT INTO settings (key, value_json, updated_at) VALUES ('metrics_minute_since', :val, :ts)"),
                {
                    "val": json.dumps({"at": datetime.now(UTC).isoformat()}),
                    "ts": datetime.now(UTC).isoformat(),
                },
            )
