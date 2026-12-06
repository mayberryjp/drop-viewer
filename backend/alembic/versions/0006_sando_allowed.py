"""Store Sando classification and last successful ignore lists."""

import sqlalchemy as sa

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "drop_viewer_events",
        sa.Column("sando_allowed", sa.Boolean(), nullable=False, server_default="0"),
    )
    op.create_table(
        "drop_viewer_sando_snapshots",
        sa.Column("url", sa.String(), primary_key=True),
        sa.Column("etag", sa.String()),
        sa.Column("rules", sa.JSON(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("drop_viewer_sando_snapshots")
    op.drop_column("drop_viewer_events", "sando_allowed")
