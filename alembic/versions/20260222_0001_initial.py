"""initial star-schema tables

Revision ID: 20260222_0001
Revises:
Create Date: 2026-02-22 00:00:00
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "20260222_0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS properties")

    op.create_table(
        "outward_codes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("code", sa.String(length=8), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code"),
        schema="properties",
    )

    op.create_table(
        "postcodes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("postcode", sa.String(length=16), nullable=False),
        sa.Column("outward_code_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["outward_code_id"], ["properties.outward_codes.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("postcode"),
        schema="properties",
    )
    op.create_index("ix_postcodes_outward_code_id", "postcodes", ["outward_code_id"], unique=False, schema="properties")

    op.create_table(
        "postcode_groups",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("group_name", sa.String(length=64), nullable=False),
        sa.Column("source_file", sa.String(length=255), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("group_name"),
        schema="properties",
    )

    op.create_table(
        "postcode_group_members",
        sa.Column("group_id", sa.Integer(), nullable=False),
        sa.Column("postcode_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["group_id"], ["properties.postcode_groups.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["postcode_id"], ["properties.postcodes.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("group_id", "postcode_id"),
        schema="properties",
    )
    op.create_index(
        "ix_postcode_group_members_postcode_id",
        "postcode_group_members",
        ["postcode_id"],
        unique=False,
        schema="properties",
    )

    op.create_table(
        "properties",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("listing_id", sa.BigInteger(), nullable=False),
        sa.Column("listing_url", sa.Text(), nullable=False),
        sa.Column("source_search_url", sa.Text(), nullable=False),
        sa.Column("source_website", sa.String(length=64), nullable=False),
        sa.Column("outward_code_id", sa.Integer(), nullable=False),
        sa.Column("postcode_group_id", sa.Integer(), nullable=True),
        sa.Column("price", sa.BigInteger(), nullable=True),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["outward_code_id"], ["properties.outward_codes.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["postcode_group_id"], ["properties.postcode_groups.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("listing_id"),
        schema="properties",
    )
    op.create_index("ix_properties_outward_code_id", "properties", ["outward_code_id"], unique=False, schema="properties")
    op.create_index("ix_properties_postcode_group_id", "properties", ["postcode_group_id"], unique=False, schema="properties")


def downgrade() -> None:
    op.drop_index("ix_properties_postcode_group_id", table_name="properties", schema="properties")
    op.drop_index("ix_properties_outward_code_id", table_name="properties", schema="properties")
    op.drop_table("properties", schema="properties")

    op.drop_index(
        "ix_postcode_group_members_postcode_id",
        table_name="postcode_group_members",
        schema="properties",
    )
    op.drop_table("postcode_group_members", schema="properties")
    op.drop_table("postcode_groups", schema="properties")

    op.drop_index("ix_postcodes_outward_code_id", table_name="postcodes", schema="properties")
    op.drop_table("postcodes", schema="properties")
    op.drop_table("outward_codes", schema="properties")
