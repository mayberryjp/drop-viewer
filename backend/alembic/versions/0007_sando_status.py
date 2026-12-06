"""Persist Sando sync status and index Sando-filtered pattern queries."""

import sqlalchemy as sa

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "drop_viewer_sando_status",
        sa.Column("url", sa.String(), primary_key=True),
        sa.Column("last_attempt", sa.String()),
        sa.Column("last_sync", sa.String()),
        sa.Column("entry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text()),
    )
    op.execute(
        "INSERT INTO drop_viewer_sando_status (url, entry_count)"
        " SELECT url, json_array_length(rules) FROM drop_viewer_sando_snapshots",
    )
    op.create_index(
        "ix_drop_viewer_sando_pattern", "drop_viewer_events",
        ["sando_allowed", "client_ip", "server_ip", "server_port",
         "timestamp_key", "action", "hostname"],
    )
    op.create_index(
        "ix_drop_viewer_sando_id", "drop_viewer_events",
        ["sando_allowed", "id", "client_ip", "server_ip", "server_port", "action", "hostname"],
    )


def downgrade() -> None:
    op.drop_index("ix_drop_viewer_sando_id", table_name="drop_viewer_events")
    op.drop_index("ix_drop_viewer_sando_pattern", table_name="drop_viewer_events")
    op.drop_table("drop_viewer_sando_status")
