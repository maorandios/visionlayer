"""Alembic: semantic hybrid object-index fields on semantic_index_states.

Revision ID: 0011_semantic_hybrid_fields
Revises: 0010_semantic_index_states
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0011_semantic_hybrid_fields"
down_revision = "0010_semantic_index_states"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("semantic_index_states") as batch:
        batch.add_column(sa.Column("indexed_objects", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("index_mode", sa.String(length=32), nullable=True))
        batch.add_column(sa.Column("object_counts_json", sa.Text(), nullable=True))
        batch.add_column(
            sa.Column("has_scene_index", sa.Boolean(), nullable=False, server_default=sa.false())
        )
        batch.add_column(
            sa.Column("has_object_index", sa.Boolean(), nullable=False, server_default=sa.false())
        )


def downgrade() -> None:
    with op.batch_alter_table("semantic_index_states") as batch:
        batch.drop_column("has_object_index")
        batch.drop_column("has_scene_index")
        batch.drop_column("object_counts_json")
        batch.drop_column("index_mode")
        batch.drop_column("indexed_objects")
