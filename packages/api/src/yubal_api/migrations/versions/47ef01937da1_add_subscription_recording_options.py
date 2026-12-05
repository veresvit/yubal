"""Add subscription recording selection and album edition.

Revision ID: 47ef01937da1
Revises: 03132d5514f9
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "47ef01937da1"
down_revision: str | Sequence[str] | None = "03132d5514f9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        "subscriptions",
        sa.Column(
            "recording_selection",
            sa.VARCHAR(length=9),
            nullable=False,
            server_default="CANONICAL",
        ),
    )
    op.add_column(
        "subscriptions",
        sa.Column("album_edition", sa.VARCHAR(length=80), nullable=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("subscriptions", "album_edition")
    op.drop_column("subscriptions", "recording_selection")
