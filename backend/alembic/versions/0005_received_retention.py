"""Index normalized arrival times for retention cleanup."""

import sqlalchemy as sa

from alembic import op
from drop_viewer.db import arrival_time_key

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "drop_viewer_events",
        sa.Column("received_at_key", sa.String(), nullable=False, server_default=""),
    )
    events = sa.table(
        "drop_viewer_events",
        sa.column("id", sa.Integer()),
        sa.column("received_at", sa.String()),
        sa.column("received_at_key", sa.String()),
    )
    connection = op.get_bind()
    last_id = 0
    while rows := connection.execute(
        sa.select(events.c.id, events.c.received_at)
        .where(events.c.id > last_id).order_by(events.c.id).limit(1000),
    ).all():
        connection.execute(
            sa.update(events).where(events.c.id == sa.bindparam("event_row_id"))
            .values(received_at_key=sa.bindparam("arrival_key")),
            [
                {"event_row_id": row.id, "arrival_key": arrival_time_key(row.received_at)}
                for row in rows
            ],
        )
        last_id = rows[-1].id
    op.create_index(
        "ix_drop_viewer_received", "drop_viewer_events", ["received_at_key"],
    )


def downgrade() -> None:
    op.drop_index("ix_drop_viewer_received", table_name="drop_viewer_events")
    op.drop_column("drop_viewer_events", "received_at_key")
