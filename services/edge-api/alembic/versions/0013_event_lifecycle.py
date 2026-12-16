"""Phase 3.3.5D.1 — security event lifecycle, assignment, activity, indexes.

Additive only: existing event rows are preserved. Legacy ``state='acknowledged'``
values are left unchanged (not rewritten as resolved / confirmed threat).

Revision ID: 0013_event_lifecycle
Revises: 0012_camera_detection_fps
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0013_event_lifecycle"
down_revision = "0012_camera_detection_fps"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("events") as batch:
        batch.add_column(sa.Column("revision", sa.Integer(), nullable=False, server_default="1"))
        batch.add_column(sa.Column("assigned_user_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("first_acknowledged_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("first_response_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("resolved_by_user_id", sa.String(length=36), nullable=True))
        batch.add_column(sa.Column("resolution_disposition", sa.String(length=64), nullable=True))
        batch.add_column(sa.Column("resolution_reason", sa.Text(), nullable=True))
        batch.add_column(
            sa.Column("context_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'"))
        )

    op.create_index("ix_events_assigned_user_id", "events", ["assigned_user_id"])
    op.create_index("ix_events_state_created_at", "events", ["state", "created_at"])
    op.create_index("ix_events_camera_created_at", "events", ["camera_id", "created_at"])
    op.create_index("ix_events_severity_created_at", "events", ["severity", "created_at"])
    op.create_index("ix_events_assigned_state", "events", ["assigned_user_id", "state"])

    op.create_table(
        "event_activities",
        sa.Column("id", sa.String(length=64), primary_key=True),
        sa.Column("event_id", sa.String(length=64), nullable=False),
        sa.Column("actor_user_id", sa.String(length=36), nullable=True),
        sa.Column("actor_username", sa.String(length=64), nullable=True),
        sa.Column("actor_origin", sa.String(length=32), nullable=False, server_default="system"),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("previous_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("new_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("metadata_json", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_event_activities_event_id", "event_activities", ["event_id"])
    op.create_index(
        "ix_event_activities_event_created",
        "event_activities",
        ["event_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_event_activities_event_created", table_name="event_activities")
    op.drop_index("ix_event_activities_event_id", table_name="event_activities")
    op.drop_table("event_activities")

    op.drop_index("ix_events_assigned_state", table_name="events")
    op.drop_index("ix_events_severity_created_at", table_name="events")
    op.drop_index("ix_events_camera_created_at", table_name="events")
    op.drop_index("ix_events_state_created_at", table_name="events")
    op.drop_index("ix_events_assigned_user_id", table_name="events")

    with op.batch_alter_table("events") as batch:
        batch.drop_column("context_json")
        batch.drop_column("resolution_reason")
        batch.drop_column("resolution_disposition")
        batch.drop_column("resolved_by_user_id")
        batch.drop_column("resolved_at")
        batch.drop_column("first_response_at")
        batch.drop_column("first_acknowledged_at")
        batch.drop_column("assigned_user_id")
        batch.drop_column("revision")
