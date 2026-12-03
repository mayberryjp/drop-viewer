"""Index normalized connection patterns and visibility lookups."""

import sqlalchemy as sa

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    reverse = (
        "json_extract(payload, '$.source.port')"
        " < json_extract(payload, '$.destination.port')"
    )
    for name, type_, expression in (
        ("client_ip", sa.String(), f"CASE WHEN {reverse}"
         " THEN destination_ip ELSE source_ip END"),
        ("server_ip", sa.String(), f"CASE WHEN {reverse}"
         " THEN source_ip ELSE destination_ip END"),
        ("server_port", sa.Integer(), f"CASE WHEN {reverse}"
         " THEN json_extract(payload, '$.source.port')"
         " ELSE json_extract(payload, '$.destination.port') END"),
    ):
        op.add_column(
            "drop_viewer_events",
            sa.Column(name, type_, sa.Computed(expression, persisted=False)),
        )
    op.create_index(
        "ix_drop_viewer_pattern", "drop_viewer_events",
        ["client_ip", "server_ip", "server_port", "timestamp_key", "action", "hostname"],
    )
    op.create_index(
        "ix_drop_viewer_hidden_pattern", "drop_viewer_hidden_patterns",
        ["client_ip", "server_ip", "server_port"],
    )


def downgrade() -> None:
    op.drop_index("ix_drop_viewer_hidden_pattern", table_name="drop_viewer_hidden_patterns")
    op.drop_index("ix_drop_viewer_pattern", table_name="drop_viewer_events")
    for name in ("server_port", "server_ip", "client_ip"):
        op.drop_column("drop_viewer_events", name)
