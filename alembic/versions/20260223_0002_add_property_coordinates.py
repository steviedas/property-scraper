"""add latitude/longitude to properties table

Revision ID: 20260223_0002
Revises: 20260222_0001
Create Date: 2026-02-23 00:00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "20260223_0002"
down_revision = "20260222_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("properties", sa.Column("latitude", sa.Float(), nullable=True), schema="properties")
    op.add_column("properties", sa.Column("longitude", sa.Float(), nullable=True), schema="properties")


def downgrade() -> None:
    op.drop_column("properties", "longitude", schema="properties")
    op.drop_column("properties", "latitude", schema="properties")
