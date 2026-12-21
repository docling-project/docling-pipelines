# SPDX-FileCopyrightText: The Docling-pipeline Contributors
# SPDX-License-Identifier: MIT

"""create slack answer lease table

Revision ID: 001_create_slack_answer_lease
Revises:
Create Date: 2026-12-18 12:00:00.000000

"""

import sqlalchemy as sa
from alembic import op

revision = "001_create_slack_answer_lease"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create slack_answer_lease table and indexes."""
    op.create_table(
        "slack_answer_lease",
        sa.Column("team_id", sa.Text(), nullable=False),
        sa.Column("channel_id", sa.Text(), nullable=False),
        sa.Column("message_ts", sa.Text(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("holder", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("state IN ('in_progress', 'completed')", name="ck_slack_answer_lease_state"),
        sa.PrimaryKeyConstraint("team_id", "channel_id", "message_ts", name="pk_slack_answer_lease"),
    )
    op.create_index(
        "idx_slack_answer_lease_completed",
        "slack_answer_lease",
        ["completed_at"],
        postgresql_where=sa.text("state = 'completed'"),
    )
    op.create_index(
        "idx_slack_answer_lease_expiry",
        "slack_answer_lease",
        ["expires_at"],
        postgresql_where=sa.text("state = 'in_progress'"),
    )


def downgrade() -> None:
    """Drop slack_answer_lease table and indexes."""
    op.drop_index("idx_slack_answer_lease_expiry", table_name="slack_answer_lease")
    op.drop_index("idx_slack_answer_lease_completed", table_name="slack_answer_lease")
    op.drop_table("slack_answer_lease")
