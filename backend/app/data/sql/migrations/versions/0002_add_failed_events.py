"""Add FailedEvents dead-letter table.

Revision ID: 0002_add_failed_events
Revises: 0001_initial_schema
Create Date: 2026-06-24

"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_add_failed_events"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "FailedEvents",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("error_message", sa.String(2000), nullable=False),
        sa.Column("retry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_retries", sa.Integer(), nullable=False, server_default="3"),
        sa.Column(
            "first_failed_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("SYSUTCDATETIME()"),
        ),
        sa.Column(
            "last_failed_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.text("SYSUTCDATETIME()"),
        ),
        sa.Column("resolved", sa.Boolean(), nullable=False, server_default="0"),
        sa.Column("resolved_at", sa.DateTime(), nullable=True),
    )
    op.create_index("ix_failed_events_resolved", "FailedEvents", ["resolved"])
    op.create_index("ix_failed_events_event_type", "FailedEvents", ["event_type"])


def downgrade() -> None:
    op.drop_index("ix_failed_events_event_type", "FailedEvents")
    op.drop_index("ix_failed_events_resolved", "FailedEvents")
    op.drop_table("FailedEvents")
