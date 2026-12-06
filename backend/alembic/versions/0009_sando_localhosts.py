"""Cache Sando localhost descriptions and their independent sync status."""

import sqlalchemy as sa

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "drop_viewer_sando_localhosts",
        sa.Column("url", sa.String(), primary_key=True),
        sa.Column("etag", sa.String()),
        sa.Column("hosts", sa.JSON()),
        sa.Column("last_attempt", sa.String()),
        sa.Column("last_sync", sa.String()),
        sa.Column("entry_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error", sa.Text()),
    )


def downgrade() -> None:
    op.drop_table("drop_viewer_sando_localhosts")
