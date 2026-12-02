"""Create firewall drop storage."""

import sqlalchemy as sa

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "drop_viewer_events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("event_id", sa.String, nullable=False, unique=True),
        sa.Column("timestamp_key", sa.String, nullable=False),
        sa.Column("received_at", sa.String, nullable=False),
        sa.Column("hostname", sa.String, nullable=False),
        sa.Column("interface", sa.String, nullable=False),
        sa.Column("action", sa.String, nullable=False),
        sa.Column("direction", sa.String, nullable=False),
        sa.Column("reason", sa.String, nullable=False),
        sa.Column("source_ip", sa.String),
        sa.Column("destination_ip", sa.String),
        sa.Column("rule_id", sa.String, nullable=False),
        sa.Column("protocol", sa.Integer),
        sa.Column("payload", sa.JSON, nullable=False),
    )
    op.create_index("ix_drop_viewer_timestamp", "drop_viewer_events", ["timestamp_key"])
    op.create_index("ix_drop_viewer_host_id", "drop_viewer_events", ["hostname", "id"])
    op.create_index("ix_drop_viewer_action_id", "drop_viewer_events", ["action", "id"])


def downgrade() -> None:
    op.drop_table("drop_viewer_events")
