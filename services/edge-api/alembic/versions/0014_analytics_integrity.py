"""Analytics 1.0 — minute-ready samples, geometry revisions, occupancy history, prefs.

Additive only. Existing metric samples, ledger rows, definitions, zones and lines are preserved.

Revision ID: 0014_analytics_integrity
Revises: 0013_event_lifecycle
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0014_analytics_integrity"
down_revision = "0013_event_lifecycle"
branch_labels = None
depends_on = None


def _cols(table: str) -> set[str]:
    bind = op.get_bind()
    rows = bind.execute(sa.text(f"PRAGMA table_info({table})")).fetchall()
    return {str(r[1]) for r in rows}


def _add(table: str, column: str, ddl: str) -> None:
    if column not in _cols(table):
        op.execute(sa.text(f"ALTER TABLE {table} ADD COLUMN {ddl}"))


def upgrade() -> None:
    _add("zones", "revision", "revision INTEGER NOT NULL DEFAULT 1")
    _add("lines", "revision", "revision INTEGER NOT NULL DEFAULT 1")
    _add("metric_samples", "geometry_revision", "geometry_revision INTEGER")
    _add("metric_definitions", "geometry_revision", "geometry_revision INTEGER")
    _add("metric_definitions", "params_json", "params_json JSON NOT NULL DEFAULT '{}'")
    _add("metric_definitions", "display_order", "display_order INTEGER NOT NULL DEFAULT 0")


def downgrade() -> None:
    # Restore from the pre-migration backup rather than dropping historical tables.
    # New tables are left in place so a downgrade cannot erase occupancy history.
    pass
