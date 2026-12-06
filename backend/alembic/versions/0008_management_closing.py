"""Classify trusted management closing traffic without deleting events."""

import sqlalchemy as sa

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

PATTERN_COLUMNS = [
    "client_ip", "server_ip", "server_port", "timestamp_key", "action", "hostname",
]


def upgrade() -> None:
    op.add_column(
        "drop_viewer_events",
        sa.Column("management_closing", sa.Boolean(), nullable=False, server_default="0"),
    )
    op.drop_index("ix_drop_viewer_pattern", table_name="drop_viewer_events")
    op.drop_index("ix_drop_viewer_sando_pattern", table_name="drop_viewer_events")
    op.create_index(
        "ix_drop_viewer_pattern", "drop_viewer_events",
        [*PATTERN_COLUMNS, "management_closing"],
    )
    op.create_index(
        "ix_drop_viewer_sando_pattern", "drop_viewer_events",
        ["sando_allowed", "management_closing", *PATTERN_COLUMNS],
    )


def downgrade() -> None:
    op.drop_index("ix_drop_viewer_sando_pattern", table_name="drop_viewer_events")
    op.drop_index("ix_drop_viewer_pattern", table_name="drop_viewer_events")
    op.create_index("ix_drop_viewer_pattern", "drop_viewer_events", PATTERN_COLUMNS)
    op.create_index(
        "ix_drop_viewer_sando_pattern", "drop_viewer_events", ["sando_allowed", *PATTERN_COLUMNS],
    )
    op.drop_column("drop_viewer_events", "management_closing")
