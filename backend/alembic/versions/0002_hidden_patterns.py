"""Store hidden connection patterns without removing events."""

import sqlalchemy as sa

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "drop_viewer_hidden_patterns",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("client_ip", sa.String),
        sa.Column("server_ip", sa.String),
        sa.Column("server_port", sa.Integer),
    )


def downgrade() -> None:
    op.drop_table("drop_viewer_hidden_patterns")
