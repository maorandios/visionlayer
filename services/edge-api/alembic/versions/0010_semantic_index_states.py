"""Alembic: semantic_index_states — per-asset semantic index status."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect

revision: str = "0010_semantic_index_states"
down_revision: str | None = "0009_metric_definitions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(inspect(bind).get_table_names())
    if "semantic_index_states" in tables:
        return

    op.create_table(
        "semantic_index_states",
        sa.Column("asset_id", sa.String(length=64), sa.ForeignKey("video_lab_assets.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="not_indexed"),
        sa.Column("sample_interval_sec", sa.Float(), nullable=True),
        sa.Column("execution_provider", sa.String(length=32), nullable=True),
        sa.Column("effective_provider", sa.String(length=64), nullable=True),
        sa.Column("model_id", sa.String(length=200), nullable=True),
        sa.Column("model_revision", sa.String(length=64), nullable=True),
        sa.Column("index_config_version", sa.String(length=64), nullable=True),
        sa.Column("indexed_frames", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_job_id", sa.String(length=64), nullable=True),
        sa.Column("error_he", sa.Text(), nullable=True),
        sa.Column("indexed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(inspect(bind).get_table_names())
    if "semantic_index_states" in tables:
        op.drop_table("semantic_index_states")
