"""Add SKU and media metadata to product research profiles.

Revision ID: e2c6f1a9b47d
Revises: a1f4c6e8d0b2
Create Date: 2026-11-17
"""
from alembic import op
import sqlalchemy as sa

revision = "e2c6f1a9b47d"
down_revision = "a1f4c6e8d0b2"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("product_research_profiles") as batch_op:
        batch_op.add_column(sa.Column("sku", sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column("main_image_url", sa.String(length=1000), nullable=True))
        batch_op.add_column(sa.Column("image_urls", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("video_urls", sa.JSON(), nullable=True))


def downgrade():
    with op.batch_alter_table("product_research_profiles") as batch_op:
        batch_op.drop_column("video_urls")
        batch_op.drop_column("image_urls")
        batch_op.drop_column("main_image_url")
        batch_op.drop_column("sku")
