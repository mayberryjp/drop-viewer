"""Store investigation notes for normalized connection patterns."""

import sqlalchemy as sa

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "drop_viewer_pattern_notes",
        sa.Column("pattern_key", sa.String, primary_key=True),
        sa.Column("notes", sa.Text, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("drop_viewer_pattern_notes")
