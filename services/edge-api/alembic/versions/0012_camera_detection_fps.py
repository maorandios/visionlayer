"""Alembic: live RTSP camera detection rate (Phase 3.3).

Single nullable column on ``cameras``; RTSP URL/credentials reuse the existing
``rtsp_url_encrypted`` / ``username_encrypted`` / ``password_encrypted`` columns.

Revision ID: 0012_camera_detection_fps
Revises: 0011_semantic_hybrid_fields
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0012_camera_detection_fps"
down_revision = "0011_semantic_hybrid_fields"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("cameras") as batch:
        batch.add_column(sa.Column("detection_fps", sa.Float(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("cameras") as batch:
        batch.drop_column("detection_fps")
